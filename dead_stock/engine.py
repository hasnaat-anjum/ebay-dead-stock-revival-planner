"""Aging buckets, health scoring, diagnosis, repricing and planning."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from .models import Config, Listing
from .money import floor_price_cents, format_money, net_cents, profit_cents

BUCKETS = ["Fresh", "Watch", "Stale", "Dead", "Clearance"]
# Severity weight per bucket, used to rank the action plan.
BUCKET_WEIGHT = {"Fresh": 1.0, "Watch": 1.5, "Stale": 2.5, "Dead": 4.0, "Clearance": 6.0}


def bucket_for_age(age_days: int) -> str:
    """Fresh 0-30, Watch 31-60, Stale 61-90, Dead 91-180, Clearance 180+."""
    if age_days <= 30:
        return "Fresh"
    if age_days <= 60:
        return "Watch"
    if age_days <= 90:
        return "Stale"
    if age_days <= 180:
        return "Dead"
    return "Clearance"


def health_score(listing: Listing, today: date) -> int:
    """0-100 score: age (30) + views/day (30) + watcher rate (20)
    + sell-through (20).  Documented, deterministic, no black box."""
    age = listing.age_days(today)
    bucket = bucket_for_age(age)
    score = {"Fresh": 30, "Watch": 24, "Stale": 16, "Dead": 8, "Clearance": 0}[bucket]

    vpd = listing.views_per_day(today)
    if vpd >= 5:
        score += 30
    elif vpd >= 2:
        score += 24
    elif vpd >= 1:
        score += 18
    elif vpd >= 0.5:
        score += 12
    elif vpd >= 0.1:
        score += 6

    rate = listing.watcher_rate
    if rate >= 0.05:
        score += 20
    elif rate >= 0.02:
        score += 15
    elif rate >= 0.01:
        score += 10
    elif listing.watchers > 0:
        score += 5

    through = listing.sell_through
    if through >= 0.5:
        score += 20
    elif through >= 0.25:
        score += 15
    elif through >= 0.10:
        score += 10
    elif listing.sales > 0:
        score += 5
    return max(0, min(100, score))


def grade_for_score(score: int) -> tuple[str, str]:
    if score >= 80:
        return "A", "Healthy"
    if score >= 65:
        return "B", "Good"
    if score >= 50:
        return "C", "Watch"
    if score >= 35:
        return "D", "At risk"
    return "F", "Dead"


@dataclass
class Diagnosis:
    code: str
    title: str
    reason: str
    actions: list[str] = field(default_factory=list)


def diagnose(listing: Listing, today: date) -> Diagnosis:
    """Explain *why* a listing is (not) selling, with concrete actions.

    Rule order matters: the most specific, most actionable explanation
    wins.  A listing with watchers but no sales needs an offer, not a
    title rewrite; a listing nobody sees needs visibility first.
    """
    age = listing.age_days(today)
    bucket = bucket_for_age(age)
    vpd = listing.views_per_day(today)
    score = health_score(listing, today)
    extra: list[str] = []
    if listing.photo_count is not None and listing.photo_count <= 2:
        extra.append(
            f"Add photos (only {listing.photo_count} now) — aim for 6+ clear shots "
            "including size/scale and any flaws."
        )

    # 1. Healthy: fresh/watch-age, seen, and actually selling.
    if bucket in {"Fresh", "Watch"} and listing.sales > 0 and vpd >= 1 and score >= 65:
        return Diagnosis(
            "healthy",
            "Healthy — leave it alone",
            f"Selling ({listing.sales} sold) with {vpd:.1f} views/day at {age} days old.",
            ["Leave price and listing as-is.", "Re-check next week; do not markdown a seller."],
        )

    # 2. Overstock: it sells, but far too slowly for the stock on hand.
    if listing.sales > 0 and listing.quantity >= 10 and listing.sell_through < 0.30 and age >= 61:
        return Diagnosis(
            "overstock_slow",
            "Selling too slowly for the stock on hand",
            f"Only {listing.sales} sold against {listing.quantity} in stock "
            f"({listing.sell_through:.0%} sell-through) after {age} days; "
            f"{format_money(listing.capital_tied_cents)} is tied up.",
            [
                "Apply the suggested markdown (never below the profit floor).",
                "Consider a multi-buy / bundle offer to move units faster.",
                "Pause reordering this SKU until stock drops below 10 units.",
            ]
            + extra,
        )

    # 3. Watchers but no sales: demand exists, price/offer is the blocker.
    if listing.watchers >= 3 and listing.sales == 0 and listing.views >= 20:
        return Diagnosis(
            "watchers_no_sales",
            "Watchers but no sales — send an offer",
            f"{listing.watchers} watchers from {listing.views} views and zero sales: "
            "buyers are interested but waiting.",
            [
                "Send an offer to watchers at (or near) the suggested price.",
                "If offers are ignored for 7 days, apply the markdown publicly.",
                "Check shipping cost/time — a surprise shipping charge kills watcher conversion.",
            ]
            + extra,
        )

    # 4. Plenty of views, almost no watchers: price or trust problem.
    if listing.views >= 50 and listing.watcher_rate < 0.01 and listing.sales == 0:
        return Diagnosis(
            "views_no_watchers",
            "Views but no watchers — price/trust problem",
            f"{listing.views} views but only {listing.watchers} watchers "
            f"({listing.watcher_rate:.1%} watcher rate): buyers look and leave.",
            [
                "Compare against sold listings for the same item; reprice toward the sold range.",
                "Strengthen trust signals: returns policy, dispatch time, item specifics, condition notes.",
                "Make the first photo and title match exactly what buyers searched for.",
            ]
            + extra,
        )

    # 5. Barely seen: visibility problem (title / photos / stale listing).
    if age >= 31 and vpd < 0.5:
        return Diagnosis(
            "low_views",
            "Low views — title/photos/relist problem",
            f"Only {listing.views} views in {age} days ({vpd:.2f}/day): "
            "buyers are not finding or not clicking this listing.",
            [
                "Rewrite the title with the exact keywords buyers search (brand, model, size, condition).",
                "Replace the main photo with a bright, plain-background shot.",
                "End and relist (or 'Sell similar') to reset listing age, then monitor views for 7 days.",
            ]
            + extra,
        )

    # 6. Old and never sold, without a more specific signal above.
    if age >= 91 and listing.sales == 0:
        return Diagnosis(
            "dead_no_sales",
            "Dead listing — markdown and relist",
            f"No sales in {age} days ({bucket} bucket).",
            [
                "Apply the suggested markdown, then relist with refreshed title/photos.",
                "If it still does not move in 30 days, bundle it or move it to clearance/another channel.",
            ]
            + extra,
        )

    # 7. Selling, just slowly.
    if listing.sales > 0:
        return Diagnosis(
            "slow_but_selling",
            "Slow but selling — small nudge",
            f"{listing.sales} sold in {age} days with {listing.quantity} left.",
            [
                "Apply the gentle suggested markdown for its bucket.",
                "Send offers to watchers before cutting the public price further.",
            ]
            + extra,
        )

    # 8. Default: too new / not enough signal to panic.
    return Diagnosis(
        "monitor",
        "Monitor — not enough signal yet",
        f"{age} days old, {listing.views} views, {listing.watchers} watchers, no sales yet.",
        [
            "Leave price for now and re-check in 7 days.",
            "Improve title keywords and photos while you wait.",
        ]
        + extra,
    )


@dataclass
class Repricing:
    bucket: str
    ladder_percent: int
    floor_cents: int
    suggested_cents: int
    capped_at_floor: bool
    blocked_below_floor: bool
    discount_percent: float
    profit_at_suggested_cents: int
    net_at_suggested_cents: int
    cash_freed_cents: int  # suggested price x quantity, if all stock sells
    capital_tied_cents: int
    note: str


def reprice(listing: Listing, today: date, config: Config, diagnosis: Diagnosis | None = None) -> Repricing:
    """Markdown-ladder price, hard-capped at the profit floor.

    The suggested price is never below ``floor_price_cents``.  If the
    current price is already at/below the floor, no markdown is
    suggested at all -- relisting/refreshing is the safe move.
    """
    bucket = bucket_for_age(listing.age_days(today))
    ladder = int(config.markdown_ladder.get(bucket, 0))
    floor = floor_price_cents(
        listing.cost_cents, config.fee_bps, config.fixed_fee_cents, config.min_margin_bps
    )
    price = listing.price_cents
    diagnosis = diagnosis or diagnose(listing, today)

    capped = False
    blocked = False
    if diagnosis.code == "healthy" or ladder == 0:
        suggested = price
        note = "No markdown: listing is healthy / in the Fresh bucket."
        if diagnosis.code != "healthy" and ladder == 0:
            note = "No markdown in the Fresh bucket; fix visibility first if needed."
    elif price <= floor:
        suggested = price
        blocked = True
        note = (
            f"Current price {format_money(price)} is already at/below the profit floor "
            f"{format_money(floor)} (cost + {config.min_margin_percent:g}% after "
            f"{config.fee_percent:g}% + {format_money(config.fixed_fee_cents)} fees). "
            "Do not markdown — relist/refresh title and photos instead."
        )
    else:
        raw = (price * (100 - ladder) + 50) // 100  # round half-up to cents
        if raw < floor:
            suggested = floor
            capped = True
            note = (
                f"{ladder}% ladder price {format_money(raw)} would break the profit floor "
                f"{format_money(floor)}, so the markdown is capped at the floor."
            )
        else:
            suggested = raw
            note = f"{ladder}% {bucket}-bucket markdown, safely above the {format_money(floor)} floor."

    discount = round((price - suggested) / price * 100, 2) if price else 0.0
    return Repricing(
        bucket=bucket,
        ladder_percent=ladder,
        floor_cents=floor,
        suggested_cents=suggested,
        capped_at_floor=capped,
        blocked_below_floor=blocked,
        discount_percent=discount,
        profit_at_suggested_cents=profit_cents(
            suggested, listing.cost_cents, config.fee_bps, config.fixed_fee_cents
        ),
        net_at_suggested_cents=net_cents(suggested, config.fee_bps, config.fixed_fee_cents),
        cash_freed_cents=suggested * listing.quantity,
        capital_tied_cents=listing.capital_tied_cents,
        note=note,
    )


@dataclass
class Assessment:
    listing: Listing
    age_days: int
    bucket: str
    health: int
    grade: str
    label: str
    diagnosis: Diagnosis
    repricing: Repricing

    @property
    def priority_score(self) -> float:
        """Capital tied up, weighted by bucket severity."""
        return self.listing.capital_tied_cents * BUCKET_WEIGHT[self.bucket]


def assess(listing: Listing, today: date, config: Config) -> Assessment:
    diagnosis = diagnose(listing, today)
    score = health_score(listing, today)
    grade, label = grade_for_score(score)
    age = listing.age_days(today)
    return Assessment(
        listing=listing,
        age_days=age,
        bucket=bucket_for_age(age),
        health=score,
        grade=grade,
        label=label,
        diagnosis=diagnosis,
        repricing=reprice(listing, today, config, diagnosis),
    )


def assess_all(listings: list[Listing], today: date, config: Config) -> list[Assessment]:
    return [assess(item, today, config) for item in listings]


@dataclass
class PlanItem:
    rank: int
    assessment: Assessment
    primary_action: str
    day_number: int
    scheduled_date: date

    @property
    def weekday(self) -> str:
        return self.scheduled_date.strftime("%A")


def primary_action_for(assessment: Assessment) -> str:
    code = assessment.diagnosis.code
    rp = assessment.repricing
    if rp.blocked_below_floor:
        return "Relist / refresh (no markdown — at/below profit floor)"
    if code == "watchers_no_sales":
        return f"Send offer to watchers at {format_money(rp.suggested_cents)}"
    if code == "low_views":
        if rp.suggested_cents < assessment.listing.price_cents:
            return f"Relist with new title/photos + markdown to {format_money(rp.suggested_cents)}"
        return "Relist with new title/photos"
    if code == "views_no_watchers":
        return f"Reprice to {format_money(rp.suggested_cents)} + fix trust signals"
    if code in {"overstock_slow", "dead_no_sales", "slow_but_selling"}:
        return f"Markdown to {format_money(rp.suggested_cents)}"
    if code == "monitor":
        return "Monitor 7 days; improve title/photos"
    return "Leave alone"


def build_plan(
    assessments: list[Assessment],
    start_date: date,
    actions_per_day: int = 20,
) -> list[PlanItem]:
    """Prioritized, scheduled action plan.

    Healthy listings are excluded (no action needed).  The rest are
    ranked by capital tied up weighted by bucket severity, ties broken
    by lower health score, then batched ``actions_per_day`` per day.
    """
    if actions_per_day < 1:
        raise ValueError("actions_per_day must be at least 1")
    actionable = [a for a in assessments if a.diagnosis.code != "healthy"]
    actionable.sort(key=lambda a: (-a.priority_score, a.health, a.listing.sku.lower()))
    plan: list[PlanItem] = []
    for index, assessment in enumerate(actionable):
        day_number = index // actions_per_day + 1
        plan.append(
            PlanItem(
                rank=index + 1,
                assessment=assessment,
                primary_action=primary_action_for(assessment),
                day_number=day_number,
                scheduled_date=start_date + timedelta(days=day_number - 1),
            )
        )
    return plan


def dashboard(assessments: list[Assessment]) -> dict:
    """Aggregate numbers for the dashboard / reports."""
    total_capital = sum(a.listing.capital_tied_cents for a in assessments)
    dead_capital = sum(
        a.listing.capital_tied_cents for a in assessments if a.bucket in {"Dead", "Clearance"}
    )
    bucket_counts = {bucket: 0 for bucket in BUCKETS}
    bucket_capital = {bucket: 0 for bucket in BUCKETS}
    for a in assessments:
        bucket_counts[a.bucket] += 1
        bucket_capital[a.bucket] += a.listing.capital_tied_cents
    traps = sorted(assessments, key=lambda a: -a.listing.capital_tied_cents)[:5]
    return {
        "total_listings": len(assessments),
        "total_units": sum(a.listing.quantity for a in assessments),
        "capital_tied_cents": total_capital,
        "dead_clearance_capital_cents": dead_capital,
        "dead_clearance_percent": round(dead_capital / total_capital * 100, 2) if total_capital else 0.0,
        "bucket_counts": bucket_counts,
        "bucket_capital_cents": bucket_capital,
        "average_age_days": round(
            sum(a.age_days for a in assessments) / len(assessments), 1
        )
        if assessments
        else 0.0,
        "average_health": round(sum(a.health for a in assessments) / len(assessments), 1)
        if assessments
        else 0.0,
        "top_capital_traps": [
            {
                "sku": a.listing.sku,
                "title": a.listing.title,
                "bucket": a.bucket,
                "capital_tied_cents": a.listing.capital_tied_cents,
                "quantity": a.listing.quantity,
            }
            for a in traps
        ],
    }
