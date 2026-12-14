"""Command-line interface.

Subcommands: demo, import, add, list, dashboard, plan, export, history.
Exit codes: 0 success, 1 user/data error, 2 argument error (argparse).
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from .csv_io import import_csv_file, parse_date
from .demo import demo_listings
from .engine import assess_all, build_plan
from .models import Config, Listing
from .money import format_money, parse_money
from .reports import (
    action_plan_csv,
    dashboard_text,
    listings_csv,
    plan_text,
    report_html,
    report_json,
    report_markdown,
)
from .store import DEFAULT_STORE, Store


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--store", default=str(DEFAULT_STORE),
                        help="JSON store file (default: %(default)s)")
    parser.add_argument("--today", default=None,
                        help="Treat this YYYY-MM-DD as today (testing / reproducible reports)")
    parser.add_argument("--fee-percent", type=float, default=13.25,
                        help="Marketplace percentage fee (default: 13.25)")
    parser.add_argument("--fixed-fee", default="0.30",
                        help="Fixed per-order fee in dollars (default: 0.30)")
    parser.add_argument("--min-margin", type=float, default=10,
                        help="Minimum margin over cost, percent, kept after fees (default: 10)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="planner.py",
        description="eBay Dead Stock Revival Planner — find stale listings, "
        "diagnose why they are not selling, and generate a markdown + "
        "relist plan that never drops below your profit floor.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("demo", help="Load the built-in 14-listing demo dataset")
    _add_common(p)

    p = sub.add_parser("import", help="Import listings from a CSV file (Seller Hub headers supported)")
    _add_common(p)
    p.add_argument("csv_file", help="Path to the CSV file")

    p = sub.add_parser("add", help="Add or update one listing")
    _add_common(p)
    p.add_argument("--sku", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--price", required=True, help="Current price, e.g. 39.99")
    p.add_argument("--cost", required=True, help="Unit cost, e.g. 18.00")
    p.add_argument("--listed-date", required=True, help="YYYY-MM-DD")
    p.add_argument("--channel", default="eBay")
    p.add_argument("--category", default="Uncategorized")
    p.add_argument("--quantity", type=int, default=1)
    p.add_argument("--views", type=int, default=0)
    p.add_argument("--watchers", type=int, default=0)
    p.add_argument("--sales", type=int, default=0, help="Units sold so far")
    p.add_argument("--last-sale-date", default=None, help="YYYY-MM-DD")
    p.add_argument("--photo-count", type=int, default=None)

    p = sub.add_parser("list", help="List listings with bucket, health and diagnosis")
    _add_common(p)
    p.add_argument("--bucket", choices=["Fresh", "Watch", "Stale", "Dead", "Clearance"],
                   default=None, help="Only show this aging bucket")
    p.add_argument("--sort", choices=["capital", "health", "age"], default="capital",
                   help="Sort order (default: capital tied up, highest first)")

    p = sub.add_parser("dashboard", help="Show capital tied up, buckets and top traps")
    _add_common(p)

    p = sub.add_parser("plan", help="Prioritized, scheduled markdown + relist action plan")
    _add_common(p)
    p.add_argument("--actions-per-day", type=int, default=20,
                   help="How many actions you can do per day (default: 20)")
    p.add_argument("--start-date", default=None, help="First plan day, YYYY-MM-DD (default: today)")
    p.add_argument("--format", choices=["text", "md", "csv", "json"], default="text")
    p.add_argument("--output", default=None, help="Write to this file instead of stdout")

    p = sub.add_parser("export", help="Export listings / plan as CSV, JSON, Markdown or HTML")
    _add_common(p)
    p.add_argument("--format", choices=["csv", "json", "md", "html", "action-csv"],
                   default="md", help="Export format (default: md)")
    p.add_argument("--actions-per-day", type=int, default=20)
    p.add_argument("--start-date", default=None, help="First plan day, YYYY-MM-DD (default: today)")
    p.add_argument("--output", default=None, help="Write to this file instead of stdout")

    p = sub.add_parser("history", help="Show import / plan / export history")
    _add_common(p)
    return parser


def _config(args) -> Config:
    return Config.from_percents(
        fee_percent=args.fee_percent,
        fixed_fee_cents=parse_money(args.fixed_fee),
        min_margin_percent=args.min_margin,
        actions_per_day=getattr(args, "actions_per_day", 20),
    )


def _today(args) -> date:
    return parse_date(args.today) if getattr(args, "today", None) else date.today()


def _emit(text: str, output: str | None) -> None:
    if output:
        Path(output).write_text(text, encoding="utf-8")
        print(f"Wrote {output} ({len(text)} characters)")
    else:
        sys.stdout.write(text)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = _config(args)
        today = _today(args)
        store = Store(args.store).load()

        if args.command == "demo":
            added, updated = store.upsert_many(demo_listings(today))
            store.record("demo", f"Loaded demo dataset ({added} added, {updated} updated)")
            store.save()
            print(f"Demo data loaded: {added} added, {updated} updated "
                  f"({len(store.listings)} listings in store).")
            print("Next: python3 planner.py dashboard   and   python3 planner.py plan")
            return 0

        if args.command == "import":
            result = import_csv_file(args.csv_file)
            added, updated = store.upsert_many(result.listings)
            store.record(
                "import",
                f"{args.csv_file}: {added} added, {updated} updated, {result.skipped} skipped",
            )
            store.save()
            print(f"Imported {args.csv_file}: {added} added, {updated} updated, "
                  f"{result.skipped} bad row(s) skipped.")
            for error in result.errors[:10]:
                print(f"  skipped {error}")
            return 0

        if args.command == "add":
            listing = Listing(
                sku=args.sku, title=args.title, channel=args.channel,
                category=args.category, price_cents=parse_money(args.price),
                cost_cents=parse_money(args.cost), quantity=args.quantity,
                views=args.views, watchers=args.watchers, sales=args.sales,
                listed_date=parse_date(args.listed_date),
                last_sale_date=parse_date(args.last_sale_date) if args.last_sale_date else None,
                photo_count=args.photo_count,
            )
            added, updated = store.upsert_many([listing])
            store.record("add", f"{listing.sku} ({'added' if added else 'updated'})")
            store.save()
            print(f"{'Added' if added else 'Updated'} {listing.sku} — {listing.title} "
                  f"at {format_money(listing.price_cents)}.")
            return 0

        if args.command == "history":
            if not store.history:
                print("No history yet.")
            for entry in store.history:
                print(f"{entry['timestamp']}  {entry['event']:<8}  {entry['detail']}")
            return 0

        assessments = assess_all(store.listings, today, config)
        if not assessments:
            print("No listings in store yet. Run: python3 planner.py demo "
                  "or import a CSV first.", file=sys.stderr)
            return 1

        if args.command == "list":
            shown = [a for a in assessments if not args.bucket or a.bucket == args.bucket]
            key = {
                "capital": lambda a: -a.listing.capital_tied_cents,
                "health": lambda a: a.health,
                "age": lambda a: -a.age_days,
            }[args.sort]
            shown.sort(key=key)
            for a in shown:
                item = a.listing
                print(f"{item.sku:<8} [{a.bucket:<9}] {a.age_days:>3}d  health {a.health:>3}/100 "
                      f"({a.grade})  {format_money(item.price_cents):>9}  qty {item.quantity:<3} "
                      f"capital {format_money(item.capital_tied_cents):>10}  "
                      f"{a.diagnosis.code:<18} {item.title}")
            print(f"\n{len(shown)} listing(s) shown.")
            return 0

        if args.command == "dashboard":
            sys.stdout.write(dashboard_text(assessments, today))
            return 0

        start = parse_date(args.start_date) if getattr(args, "start_date", None) else today
        plan = build_plan(assessments, start, config.actions_per_day)

        if args.command == "plan":
            store.record("plan", f"{len(plan)} actions from {start.isoformat()}, "
                                 f"{config.actions_per_day}/day")
            store.save()
            text = {
                "text": lambda: plan_text(plan, config.actions_per_day),
                "md": lambda: report_markdown(assessments, plan, today, config),
                "csv": lambda: action_plan_csv(plan),
                "json": lambda: report_json(assessments, plan, today, config),
            }[args.format]()
            _emit(text, args.output)
            return 0

        if args.command == "export":
            text = {
                "csv": lambda: listings_csv(assessments),
                "json": lambda: report_json(assessments, plan, today, config),
                "md": lambda: report_markdown(assessments, plan, today, config),
                "html": lambda: report_html(assessments, plan, today, config),
                "action-csv": lambda: action_plan_csv(plan),
            }[args.format]()
            store.record("export", f"{args.format} export"
                                   + (f" to {args.output}" if args.output else ""))
            store.save()
            _emit(text, args.output)
            return 0

        print(f"Unknown command: {args.command}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"Error: file not found: {exc.filename or exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
