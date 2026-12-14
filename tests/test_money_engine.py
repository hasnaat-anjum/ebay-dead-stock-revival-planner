import unittest
from datetime import date, timedelta

from dead_stock.engine import (
    assess,
    bucket_for_age,
    build_plan,
    dashboard,
    diagnose,
    grade_for_score,
    health_score,
    reprice,
)
from dead_stock.models import Config, Listing
from dead_stock.money import (
    fee_cents,
    floor_price_cents,
    format_money,
    format_money_plain,
    net_cents,
    parse_money,
    percent_to_bps,
    profit_cents,
)

TODAY = date(2026, 12, 14)


def make(age=100, price=10000, cost=1000, qty=5, views=0, watchers=0, sales=0, **kw):
    return Listing(
        sku=kw.pop("sku", "SKU-1"),
        title=kw.pop("title", "Test Item"),
        price_cents=price,
        cost_cents=cost,
        quantity=qty,
        views=views,
        watchers=watchers,
        sales=sales,
        listed_date=TODAY - timedelta(days=age),
        **kw,
    )


class MoneyTests(unittest.TestCase):
    def test_parse_plain(self):
        self.assertEqual(parse_money("39.99"), 3999)

    def test_parse_dollar_and_commas(self):
        self.assertEqual(parse_money("$1,234.56"), 123456)

    def test_parse_whole_dollars(self):
        self.assertEqual(parse_money("12"), 1200)
        self.assertEqual(parse_money(12), 1200)

    def test_parse_one_decimal(self):
        self.assertEqual(parse_money("12.5"), 1250)

    def test_parse_rounds_half_up(self):
        self.assertEqual(parse_money("1.005"), 101)

    def test_parse_negative(self):
        self.assertEqual(parse_money("-$5.00"), -500)

    def test_parse_invalid(self):
        for bad in ("", "abc", "$", "1.2.3"):
            with self.assertRaises(ValueError):
                parse_money(bad)

    def test_format_money(self):
        self.assertEqual(format_money(123456), "$1,234.56")
        self.assertEqual(format_money(-500), "-$5.00")
        self.assertEqual(format_money(5), "$0.05")

    def test_format_money_plain(self):
        self.assertEqual(format_money_plain(123456), "1234.56")
        self.assertEqual(format_money_plain(-500), "-5.00")

    def test_percent_to_bps(self):
        self.assertEqual(percent_to_bps(13.25), 1325)
        self.assertEqual(percent_to_bps(10), 1000)
        with self.assertRaises(ValueError):
            percent_to_bps(100)

    def test_fee_default(self):
        # 13.25% of $100.00 = $13.25, plus $0.30 fixed.
        self.assertEqual(fee_cents(10000), 1355)

    def test_fee_rounding_half_up(self):
        # 5107 * 13.25% = 676.6775 -> 677, + 30 = 707.
        self.assertEqual(fee_cents(5107), 707)

    def test_net_and_profit(self):
        self.assertEqual(net_cents(10000), 8645)
        self.assertEqual(profit_cents(10000, 5000), 3645)

    def test_floor_exact_cents_cost_40(self):
        # Target net $44.00; $51.07 nets exactly $44.00, $51.06 nets $43.99.
        self.assertEqual(floor_price_cents(4000), 5107)
        self.assertEqual(net_cents(5107), 4400)
        self.assertEqual(net_cents(5106), 4399)

    def test_floor_exact_cents_cost_30(self):
        self.assertEqual(floor_price_cents(3000), 3839)
        self.assertEqual(net_cents(3839), 3300)

    def test_floor_is_minimal_for_many_costs(self):
        for cost in (0, 1, 99, 500, 1234, 4000, 6200, 9999, 25000):
            floor = floor_price_cents(cost)
            target = -(-cost * 11000 // 10000)
            self.assertGreaterEqual(net_cents(floor), target, cost)
            if floor > 0:
                self.assertLess(net_cents(floor - 1), target, cost)

    def test_floor_zero_cost_covers_fixed_fee(self):
        self.assertEqual(floor_price_cents(0), 35)
        self.assertEqual(net_cents(35), 0)

    def test_floor_custom_margin_and_fee(self):
        floor = floor_price_cents(10000, fee_bps=1000, fixed_fee_cents=0, min_margin_bps=2000)
        # Target net $120 at 10% fee -> $133.33... smallest cent price:
        self.assertEqual(net_cents(floor, 1000, 0), 12000)
        self.assertLess(net_cents(floor - 1, 1000, 0), 12000)

    def test_floor_rejects_bad_inputs(self):
        with self.assertRaises(ValueError):
            floor_price_cents(-1)
        with self.assertRaises(ValueError):
            floor_price_cents(100, fee_bps=10000)


class BucketAndScoreTests(unittest.TestCase):
    def test_bucket_boundaries(self):
        cases = {0: "Fresh", 30: "Fresh", 31: "Watch", 60: "Watch",
                 61: "Stale", 90: "Stale", 91: "Dead", 180: "Dead",
                 181: "Clearance", 900: "Clearance"}
        for age, expected in cases.items():
            self.assertEqual(bucket_for_age(age), expected, age)

    def test_health_perfect(self):
        item = make(age=10, views=1000, watchers=100, sales=50, qty=10)
        self.assertEqual(health_score(item, TODAY), 100)

    def test_health_dead_zero(self):
        item = make(age=200, views=0, watchers=0, sales=0)
        self.assertEqual(health_score(item, TODAY), 0)

    def test_health_components(self):
        # Watch age 24 + 1 view/day 18 + watcher rate 3% 15 + no sales 0 = 57
        item = make(age=40, views=40, watchers=1, sales=0)  # rate 2.5% -> 15
        self.assertEqual(health_score(item, TODAY), 24 + 18 + 15)

    def test_grades(self):
        self.assertEqual(grade_for_score(80), ("A", "Healthy"))
        self.assertEqual(grade_for_score(65)[0], "B")
        self.assertEqual(grade_for_score(50)[0], "C")
        self.assertEqual(grade_for_score(35)[0], "D")
        self.assertEqual(grade_for_score(34)[0], "F")


class DiagnosisTests(unittest.TestCase):
    def code(self, item):
        return diagnose(item, TODAY).code

    def test_healthy(self):
        self.assertEqual(self.code(make(age=12, views=420, watchers=38, sales=25, qty=20)), "healthy")

    def test_overstock_slow(self):
        self.assertEqual(
            self.code(make(age=150, views=950, watchers=22, sales=4, qty=18)),
            "overstock_slow",
        )

    def test_watchers_no_sales(self):
        self.assertEqual(
            self.code(make(age=45, views=640, watchers=28, sales=0, qty=3)),
            "watchers_no_sales",
        )

    def test_views_no_watchers(self):
        self.assertEqual(
            self.code(make(age=52, views=900, watchers=2, sales=0, qty=8)),
            "views_no_watchers",
        )

    def test_low_views(self):
        self.assertEqual(
            self.code(make(age=75, views=18, watchers=0, sales=0, qty=12)),
            "low_views",
        )

    def test_dead_no_sales(self):
        # 1 view/day, 2% watcher rate, no sales, 100 days old.
        self.assertEqual(
            self.code(make(age=100, views=100, watchers=2, sales=0, qty=5)),
            "dead_no_sales",
        )

    def test_slow_but_selling(self):
        self.assertEqual(
            self.code(make(age=40, views=120, watchers=1, sales=10, qty=60)),
            "slow_but_selling",
        )

    def test_monitor(self):
        self.assertEqual(
            self.code(make(age=20, views=30, watchers=1, sales=0, qty=50)),
            "monitor",
        )

    def test_low_photo_count_adds_action(self):
        diag = diagnose(make(age=75, views=18, photo_count=1), TODAY)
        self.assertTrue(any("Add photos" in action for action in diag.actions))

    def test_every_diagnosis_has_actions_and_reason(self):
        for item in (
            make(age=12, views=420, watchers=38, sales=25),
            make(age=200, views=0),
            make(age=20, views=30, watchers=1),
        ):
            diag = diagnose(item, TODAY)
            self.assertTrue(diag.actions)
            self.assertTrue(diag.reason)


class RepricingTests(unittest.TestCase):
    def test_ladder_by_bucket(self):
        expected = {10: 10000, 45: 9500, 75: 9000, 120: 8500, 200: 7500}
        for age, suggested in expected.items():
            result = reprice(make(age=age), TODAY, Config())
            self.assertEqual(result.suggested_cents, suggested, age)

    def test_markdown_capped_at_floor(self):
        # $54.99, cost $40, Dead bucket: 15% -> $46.74 breaks $51.07 floor.
        result = reprice(make(age=135, price=5499, cost=4000, views=1200, watchers=9, sales=1),
                         TODAY, Config())
        self.assertEqual(result.suggested_cents, 5107)
        self.assertTrue(result.capped_at_floor)
        self.assertEqual(result.profit_at_suggested_cents, 400)  # exactly cost + 10%

    def test_blocked_when_already_below_floor(self):
        result = reprice(make(age=120, price=3699, cost=3000, views=40, watchers=1),
                         TODAY, Config())
        self.assertTrue(result.blocked_below_floor)
        self.assertEqual(result.suggested_cents, 3699)
        self.assertIn("relist", result.note.lower())

    def test_healthy_never_marked_down(self):
        item = make(age=45, views=900, watchers=60, sales=40, qty=10)
        self.assertEqual(diagnose(item, TODAY).code, "healthy")
        self.assertEqual(reprice(item, TODAY, Config()).suggested_cents, item.price_cents)

    def test_cash_freed_and_capital(self):
        result = reprice(make(age=120, price=10000, cost=1000, qty=5), TODAY, Config())
        self.assertEqual(result.capital_tied_cents, 5000)
        self.assertEqual(result.cash_freed_cents, 8500 * 5)

    def test_profit_at_suggested_exact(self):
        # Suggested $85.00: fee = round(1126.25)+30 = 1156, net 7344, profit 6344.
        result = reprice(make(age=120, price=10000, cost=1000), TODAY, Config())
        self.assertEqual(result.net_at_suggested_cents, 7344)
        self.assertEqual(result.profit_at_suggested_cents, 6344)

    def test_suggested_never_below_floor_unless_already_below(self):
        for age in (10, 45, 75, 120, 200):
            for cost in (500, 2000, 4500, 7000):
                result = reprice(make(age=age, price=10000, cost=cost), TODAY, Config())
                self.assertGreaterEqual(result.suggested_cents, result.floor_cents)

    def test_discount_percent(self):
        result = reprice(make(age=200, price=14999, cost=7000, views=2100, watchers=85),
                         TODAY, Config())
        self.assertEqual(result.suggested_cents, 11249)
        self.assertEqual(result.discount_percent, 25.0)


class PlanAndDashboardTests(unittest.TestCase):
    def assessments(self):
        items = [
            make(sku="HEALTHY", age=10, views=500, watchers=40, sales=30, qty=10),
            make(sku="DEAD-BIG", age=150, cost=6200, qty=18, views=950, watchers=22, sales=4),
            make(sku="CLEAR-SMALL", age=240, cost=2000, qty=9, views=25),
            make(sku="WATCH", age=45, cost=2200, qty=3, views=640, watchers=28),
        ]
        return [assess(item, TODAY, Config()) for item in items]

    def test_plan_excludes_healthy_and_ranks_by_weighted_capital(self):
        plan = build_plan(self.assessments(), TODAY, actions_per_day=20)
        self.assertEqual([p.assessment.listing.sku for p in plan],
                         ["DEAD-BIG", "CLEAR-SMALL", "WATCH"])

    def test_plan_scheduling_batches(self):
        plan = build_plan(self.assessments(), TODAY, actions_per_day=2)
        self.assertEqual([p.day_number for p in plan], [1, 1, 2])
        self.assertEqual(plan[2].scheduled_date, TODAY + timedelta(days=1))
        self.assertEqual(plan[0].weekday, "Monday")  # 2026-12-14

    def test_plan_rejects_zero_actions_per_day(self):
        with self.assertRaises(ValueError):
            build_plan(self.assessments(), TODAY, actions_per_day=0)

    def test_dashboard_totals(self):
        data = dashboard(self.assessments())
        self.assertEqual(data["total_listings"], 4)
        # capital: 1000*10 + 6200*18 + 2000*9 + 2200*3
        self.assertEqual(data["capital_tied_cents"], 10000 + 111600 + 18000 + 6600)
        self.assertEqual(data["dead_clearance_capital_cents"], 111600 + 18000)
        self.assertEqual(data["bucket_counts"]["Dead"], 1)
        self.assertEqual(data["top_capital_traps"][0]["sku"], "DEAD-BIG")

    def test_dashboard_empty(self):
        data = dashboard([])
        self.assertEqual(data["total_listings"], 0)
        self.assertEqual(data["capital_tied_cents"], 0)
        self.assertEqual(data["dead_clearance_percent"], 0.0)


if __name__ == "__main__":
    unittest.main()
