import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

from dead_stock.cli import main
from dead_stock.demo import demo_listings
from dead_stock.engine import assess_all, build_plan, dashboard
from dead_stock.models import Config, Listing
from dead_stock.reports import (
    action_plan_csv,
    listings_csv,
    report_html,
    report_json,
    report_markdown,
)

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 14)


def run_cli(*argv):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(list(argv))
    return code, stdout.getvalue(), stderr.getvalue()


class DemoDataTests(unittest.TestCase):
    def test_demo_has_14_listings_all_buckets(self):
        assessments = assess_all(demo_listings(TODAY), TODAY, Config())
        self.assertEqual(len(assessments), 14)
        counts = dashboard(assessments)["bucket_counts"]
        self.assertEqual(counts, {"Fresh": 3, "Watch": 3, "Stale": 3,
                                  "Dead": 3, "Clearance": 2})

    def test_demo_dashboard_numbers(self):
        # Hand-verified: capital = sum(cost x qty) over the 14 demo rows.
        data = dashboard(assess_all(demo_listings(TODAY), TODAY, Config()))
        self.assertEqual(data["total_units"], 268)
        self.assertEqual(data["capital_tied_cents"], 533900)
        self.assertEqual(data["dead_clearance_capital_cents"], 232600)
        self.assertEqual(data["top_capital_traps"][0]["sku"], "DS-012")
        self.assertEqual(data["top_capital_traps"][0]["capital_tied_cents"], 111600)

    def test_demo_top_action_is_ds012(self):
        assessments = assess_all(demo_listings(TODAY), TODAY, Config())
        plan = build_plan(assessments, TODAY, actions_per_day=20)
        self.assertEqual(plan[0].assessment.listing.sku, "DS-012")
        self.assertIn("$101.99", plan[0].primary_action)

    def test_demo_diagnosis_mix(self):
        codes = {a.diagnosis.code for a in assess_all(demo_listings(TODAY), TODAY, Config())}
        self.assertTrue(
            {"healthy", "watchers_no_sales", "views_no_watchers", "low_views",
             "overstock_slow", "monitor", "slow_but_selling"} <= codes
        )


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.assessments = assess_all(demo_listings(TODAY), TODAY, Config())
        self.plan = build_plan(self.assessments, TODAY, 5)

    def test_listings_csv_contains_key_data(self):
        text = listings_csv(self.assessments)
        self.assertIn("DS-012", text)
        self.assertIn("floor_price", text.splitlines()[0])
        self.assertEqual(len(text.strip().splitlines()), 15)  # header + 14

    def test_action_plan_csv_ready_for_seller_hub(self):
        text = action_plan_csv(self.plan)
        header = text.splitlines()[0]
        for column in ("rank", "day", "sku", "action", "suggested_price", "done"):
            self.assertIn(column, header)
        self.assertIn("DS-012", text.splitlines()[1])

    def test_markdown_report(self):
        text = report_markdown(self.assessments, self.plan, TODAY, Config())
        self.assertIn("# eBay Dead Stock Revival Plan", text)
        self.assertIn("$5,339.00", text)
        self.assertIn("DS-010", text)
        self.assertIn("profit floor", text)

    def test_json_report_parses(self):
        payload = json.loads(report_json(self.assessments, self.plan, TODAY, Config()))
        self.assertEqual(payload["dashboard"]["total_listings"], 14)
        self.assertEqual(payload["plan"][0]["sku"], "DS-012")
        self.assertEqual(len(payload["listings"]), 14)

    def test_html_report_escapes_titles(self):
        evil = Listing(sku="X-1", title="<script>alert(1)</script>", price_cents=1000,
                       cost_cents=400, listed_date=date(2026, 1, 1))
        assessments = assess_all([evil], TODAY, Config())
        text = report_html(assessments, build_plan(assessments, TODAY, 20), TODAY, Config())
        self.assertNotIn("<script>alert(1)</script>", text)
        self.assertIn("&lt;script&gt;", text)
        self.assertIn("<!DOCTYPE html>", text)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = str(Path(self.tmp.name) / "store.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_demo_dashboard_plan_flow(self):
        code, out, _ = run_cli("demo", "--store", self.store, "--today", "2026-12-14")
        self.assertEqual(code, 0)
        self.assertIn("14 added", out)
        code, out, _ = run_cli("dashboard", "--store", self.store, "--today", "2026-12-14")
        self.assertEqual(code, 0)
        self.assertIn("$5,339.00", out)
        self.assertIn("$2,326.00", out)
        code, out, _ = run_cli("plan", "--store", self.store, "--today", "2026-12-14",
                               "--actions-per-day", "5")
        self.assertEqual(code, 0)
        self.assertIn("DS-012", out)
        self.assertIn("Day 1", out)

    def test_demo_is_idempotent(self):
        run_cli("demo", "--store", self.store, "--today", "2026-12-14")
        code, out, _ = run_cli("demo", "--store", self.store, "--today", "2026-12-14")
        self.assertEqual(code, 0)
        self.assertIn("0 added, 14 updated", out)

    def test_list_filter_and_sort(self):
        run_cli("demo", "--store", self.store, "--today", "2026-12-14")
        code, out, _ = run_cli("list", "--store", self.store, "--today", "2026-12-14",
                               "--bucket", "Dead")
        self.assertEqual(code, 0)
        self.assertIn("3 listing(s) shown", out)
        self.assertIn("DS-012", out)
        self.assertNotIn("DS-001", out)

    def test_add_then_list(self):
        code, out, _ = run_cli(
            "add", "--store", self.store, "--sku", "NEW-1", "--title", "New Item",
            "--price", "25.00", "--cost", "10.00", "--listed-date", "2026-12-01",
            "--quantity", "4",
        )
        self.assertEqual(code, 0)
        self.assertIn("Added NEW-1", out)
        code, out, _ = run_cli("list", "--store", self.store, "--today", "2026-12-14")
        self.assertIn("NEW-1", out)

    def test_import_csv_via_cli(self):
        csv_path = Path(self.tmp.name) / "in.csv"
        csv_path.write_text(
            "Custom Label,Item Title,Current Price,Unit Cost,Start Date\n"
            "IMP-1,Imported Thing,30.00,12.00,2026-10-01\n"
            "IMP-2,Broken,xyz,12.00,2026-10-01\n",
            encoding="utf-8",
        )
        code, out, _ = run_cli("import", str(csv_path), "--store", self.store)
        self.assertEqual(code, 0)
        self.assertIn("1 added", out)
        self.assertIn("1 bad row(s) skipped", out)

    def test_export_formats_to_files(self):
        run_cli("demo", "--store", self.store, "--today", "2026-12-14")
        for fmt, marker in (("md", "# eBay Dead Stock"), ("csv", "floor_price"),
                            ("action-csv", "done"), ("html", "<!DOCTYPE html>"),
                            ("json", '"total_listings": 14')):
            out_path = Path(self.tmp.name) / f"report.{fmt}"
            code, _, _ = run_cli("export", "--store", self.store, "--today", "2026-12-14",
                                 "--format", fmt, "--output", str(out_path))
            self.assertEqual(code, 0, fmt)
            self.assertIn(marker, out_path.read_text(encoding="utf-8"), fmt)

    def test_history_records_events(self):
        run_cli("demo", "--store", self.store, "--today", "2026-12-14")
        run_cli("plan", "--store", self.store, "--today", "2026-12-14")
        code, out, _ = run_cli("history", "--store", self.store)
        self.assertEqual(code, 0)
        self.assertIn("demo", out)
        self.assertIn("plan", out)

    def test_empty_store_dashboard_exit_1(self):
        code, _, err = run_cli("dashboard", "--store", self.store)
        self.assertEqual(code, 1)
        self.assertIn("No listings", err)

    def test_missing_import_file_exit_1(self):
        code, _, err = run_cli("import", str(Path(self.tmp.name) / "nope.csv"),
                               "--store", self.store)
        self.assertEqual(code, 1)
        self.assertIn("file not found", err)

    def test_custom_fee_and_margin_flags(self):
        run_cli("demo", "--store", self.store, "--today", "2026-12-14")
        code, out, _ = run_cli("plan", "--store", self.store, "--today", "2026-12-14",
                               "--fee-percent", "10", "--fixed-fee", "0",
                               "--min-margin", "20")
        self.assertEqual(code, 0)
        self.assertIn("DS-012", out)

    def test_subprocess_help_and_demo(self):
        help_run = subprocess.run(
            [sys.executable, "planner.py", "--help"], cwd=ROOT,
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(help_run.returncode, 0)
        self.assertIn("Dead Stock Revival Planner", help_run.stdout)
        demo_run = subprocess.run(
            [sys.executable, "planner.py", "demo", "--store", self.store,
             "--today", "2026-12-14"],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(demo_run.returncode, 0)
        self.assertIn("14 added", demo_run.stdout)


if __name__ == "__main__":
    unittest.main()
