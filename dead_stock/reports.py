"""Text / CSV / JSON / Markdown / HTML report rendering."""

from __future__ import annotations

import csv
import html
import io
import json
from datetime import date

from .engine import Assessment, PlanItem, dashboard
from .models import Config
from .money import format_money, format_money_plain


def _assessment_row(a: Assessment) -> dict:
    item, rp = a.listing, a.repricing
    return {
        "sku": item.sku,
        "title": item.title,
        "channel": item.channel,
        "category": item.category,
        "bucket": a.bucket,
        "age_days": a.age_days,
        "health": a.health,
        "grade": a.grade,
        "diagnosis": a.diagnosis.code,
        "price": format_money_plain(item.price_cents),
        "cost": format_money_plain(item.cost_cents),
        "quantity": item.quantity,
        "views": item.views,
        "watchers": item.watchers,
        "sales": item.sales,
        "floor_price": format_money_plain(rp.floor_cents),
        "suggested_price": format_money_plain(rp.suggested_cents),
        "discount_percent": rp.discount_percent,
        "profit_at_suggested": format_money_plain(rp.profit_at_suggested_cents),
        "capital_tied": format_money_plain(rp.capital_tied_cents),
        "cash_freed_if_sold": format_money_plain(rp.cash_freed_cents),
    }


def listings_csv(assessments: list[Assessment]) -> str:
    rows = [_assessment_row(a) for a in assessments]
    output = io.StringIO()
    fieldnames = list(_assessment_row(assessments[0]).keys()) if assessments else [
        "sku", "title", "channel", "category", "bucket", "age_days", "health",
        "grade", "diagnosis", "price", "cost", "quantity", "views", "watchers",
        "sales", "floor_price", "suggested_price", "discount_percent",
        "profit_at_suggested", "capital_tied", "cash_freed_if_sold",
    ]
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def action_plan_csv(plan: list[PlanItem]) -> str:
    """Work-through checklist for Seller Hub: one row per action."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ["rank", "day", "date", "weekday", "sku", "title", "channel", "bucket",
         "age_days", "health", "diagnosis", "action", "current_price",
         "suggested_price", "floor_price", "discount_percent", "quantity",
         "capital_tied", "cash_freed_if_sold", "done"]
    )
    for item in plan:
        a, rp, listing = item.assessment, item.assessment.repricing, item.assessment.listing
        writer.writerow(
            [item.rank, item.day_number, item.scheduled_date.isoformat(), item.weekday,
             listing.sku, listing.title, listing.channel, a.bucket, a.age_days,
             a.health, a.diagnosis.code, item.primary_action,
             format_money_plain(listing.price_cents),
             format_money_plain(rp.suggested_cents),
             format_money_plain(rp.floor_cents), rp.discount_percent,
             listing.quantity, format_money_plain(rp.capital_tied_cents),
             format_money_plain(rp.cash_freed_cents), ""]
        )
    return output.getvalue()


def report_json(assessments: list[Assessment], plan: list[PlanItem], today: date, config: Config) -> str:
    payload = {
        "generated_for_date": today.isoformat(),
        "config": {
            "fee_percent": config.fee_percent,
            "fixed_fee": format_money_plain(config.fixed_fee_cents),
            "min_margin_percent": config.min_margin_percent,
            "markdown_ladder": config.markdown_ladder,
        },
        "dashboard": dashboard(assessments),
        "listings": [
            {
                **_assessment_row(a),
                "diagnosis_title": a.diagnosis.title,
                "diagnosis_reason": a.diagnosis.reason,
                "actions": a.diagnosis.actions,
                "repricing_note": a.repricing.note,
            }
            for a in assessments
        ],
        "plan": [
            {
                "rank": item.rank,
                "day": item.day_number,
                "date": item.scheduled_date.isoformat(),
                "sku": item.assessment.listing.sku,
                "action": item.primary_action,
            }
            for item in plan
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def dashboard_text(assessments: list[Assessment], today: date) -> str:
    data = dashboard(assessments)
    lines = [
        f"Dead Stock Dashboard — {today.isoformat()}",
        "=" * 44,
        f"Listings: {data['total_listings']}   Units in stock: {data['total_units']}",
        f"Capital tied up: {format_money(data['capital_tied_cents'])}",
        f"Dead + Clearance capital: {format_money(data['dead_clearance_capital_cents'])} "
        f"({data['dead_clearance_percent']:.1f}% of tied-up capital)",
        f"Average age: {data['average_age_days']} days   Average health: {data['average_health']}/100",
        "",
        "Aging buckets:",
    ]
    for bucket, count in data["bucket_counts"].items():
        lines.append(
            f"  {bucket:<10} {count:>3} listings   "
            f"{format_money(data['bucket_capital_cents'][bucket]):>12} tied up"
        )
    lines += ["", "Top capital traps:"]
    if data["top_capital_traps"]:
        for trap in data["top_capital_traps"]:
            lines.append(
                f"  {trap['sku']:<8} {format_money(trap['capital_tied_cents']):>10}  "
                f"({trap['bucket']}, {trap['quantity']} units)  {trap['title']}"
            )
    else:
        lines.append("  (no listings yet — run: python3 planner.py demo)")
    return "\n".join(lines) + "\n"


def plan_text(plan: list[PlanItem], actions_per_day: int) -> str:
    if not plan:
        return "Action plan: nothing to do — every listing is healthy.\n"
    lines = [f"Prioritized action plan ({len(plan)} actions, {actions_per_day}/day):", ""]
    current_day = None
    for item in plan:
        if item.day_number != current_day:
            current_day = item.day_number
            lines.append(f"Day {current_day} — {item.weekday} {item.scheduled_date.isoformat()}")
        a, rp, listing = item.assessment, item.assessment.repricing, item.assessment.listing
        lines.append(
            f"  {item.rank:>3}. [{a.bucket}] {listing.sku} {listing.title}"
        )
        lines.append(
            f"       {item.primary_action} | now {format_money(listing.price_cents)} "
            f"-> {format_money(rp.suggested_cents)} (floor {format_money(rp.floor_cents)}, "
            f"-{rp.discount_percent:g}%) | capital tied {format_money(rp.capital_tied_cents)} "
            f"| health {a.health}/100 ({a.grade})"
        )
        lines.append(f"       Why: {a.diagnosis.title}. {rp.note}")
    return "\n".join(lines) + "\n"


def report_markdown(assessments: list[Assessment], plan: list[PlanItem], today: date, config: Config) -> str:
    data = dashboard(assessments)
    lines = [
        "# eBay Dead Stock Revival Plan",
        "",
        f"Generated for {today.isoformat()} · Fees {config.fee_percent:g}% + "
        f"{format_money(config.fixed_fee_cents)} · Profit floor: cost + "
        f"{config.min_margin_percent:g}% after fees",
        "",
        "## Dashboard",
        "",
        f"- **Listings:** {data['total_listings']} ({data['total_units']} units)",
        f"- **Capital tied up:** {format_money(data['capital_tied_cents'])}",
        f"- **Dead + Clearance capital:** {format_money(data['dead_clearance_capital_cents'])} "
        f"({data['dead_clearance_percent']:.1f}%)",
        f"- **Average age:** {data['average_age_days']} days · "
        f"**Average health:** {data['average_health']}/100",
        "",
        "| Bucket | Listings | Capital tied up |",
        "|---|---:|---:|",
    ]
    for bucket, count in data["bucket_counts"].items():
        lines.append(f"| {bucket} | {count} | {format_money(data['bucket_capital_cents'][bucket])} |")
    lines += ["", "## Top capital traps", ""]
    for trap in data["top_capital_traps"]:
        lines.append(
            f"- **{trap['sku']}** — {format_money(trap['capital_tied_cents'])} "
            f"({trap['bucket']}, {trap['quantity']} units): {trap['title']}"
        )
    lines += [
        "",
        "## Prioritized action plan",
        "",
        "| Rank | Day | Date | SKU | Bucket | Action | Now | Suggested | Floor | Capital tied |",
        "|---:|---:|---|---|---|---|---:|---:|---:|---:|",
    ]
    for item in plan:
        a, rp, listing = item.assessment, item.assessment.repricing, item.assessment.listing
        title = listing.title.replace("|", "/")
        lines.append(
            f"| {item.rank} | {item.day_number} | {item.scheduled_date.isoformat()} | "
            f"{listing.sku} | {a.bucket} | {item.primary_action} — {title} | "
            f"{format_money(listing.price_cents)} | {format_money(rp.suggested_cents)} | "
            f"{format_money(rp.floor_cents)} | {format_money(rp.capital_tied_cents)} |"
        )
    lines += ["", "## Listing diagnoses", ""]
    for a in sorted(assessments, key=lambda x: x.health):
        listing, rp = a.listing, a.repricing
        lines += [
            f"### {listing.sku} — {listing.title}",
            "",
            f"- Bucket **{a.bucket}** ({a.age_days} days) · Health **{a.health}/100 ({a.grade} — {a.label})**",
            f"- Price {format_money(listing.price_cents)} · Cost {format_money(listing.cost_cents)} · "
            f"Qty {listing.quantity} · Views {listing.views} · Watchers {listing.watchers} · Sales {listing.sales}",
            f"- **Diagnosis:** {a.diagnosis.title}. {a.diagnosis.reason}",
            f"- **Repricing:** {format_money(listing.price_cents)} → {format_money(rp.suggested_cents)} "
            f"(-{rp.discount_percent:g}%, floor {format_money(rp.floor_cents)}). {rp.note}",
            f"- Profit at suggested price: {format_money(rp.profit_at_suggested_cents)}/unit · "
            f"Cash freed if all stock sells: {format_money(rp.cash_freed_cents)}",
            "- Actions:",
        ]
        lines += [f"  - {action}" for action in a.diagnosis.actions]
        lines.append("")
    return "\n".join(lines) + "\n"


def report_html(assessments: list[Assessment], plan: list[PlanItem], today: date, config: Config) -> str:
    data = dashboard(assessments)
    esc = html.escape
    bucket_rows = "".join(
        f"<tr><td>{esc(bucket)}</td><td>{count}</td>"
        f"<td>{format_money(data['bucket_capital_cents'][bucket])}</td></tr>"
        for bucket, count in data["bucket_counts"].items()
    )
    plan_rows = "".join(
        f"<tr><td>{item.rank}</td><td>Day {item.day_number}<br>{item.scheduled_date.isoformat()}</td>"
        f"<td>{esc(item.assessment.listing.sku)}</td><td>{esc(item.assessment.bucket)}</td>"
        f"<td>{esc(item.primary_action)}<br><small>{esc(item.assessment.listing.title)}</small></td>"
        f"<td>{format_money(item.assessment.listing.price_cents)}</td>"
        f"<td>{format_money(item.assessment.repricing.suggested_cents)}</td>"
        f"<td>{format_money(item.assessment.repricing.floor_cents)}</td>"
        f"<td>{format_money(item.assessment.repricing.capital_tied_cents)}</td></tr>"
        for item in plan
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>eBay Dead Stock Revival Plan — {today.isoformat()}</title>
<style>
body {{ font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 1100px; padding: 0 1rem; color: #14213d; }}
table {{ border-collapse: collapse; width: 100%; margin: 1rem 0 2rem; }}
th, td {{ border: 1px solid #d5dbe7; padding: .5rem .6rem; text-align: left; vertical-align: top; }}
th {{ background: #0a1931; color: #fff; }}
.cards {{ display: flex; gap: 1rem; flex-wrap: wrap; }}
.card {{ background: #eef2f8; border-radius: 10px; padding: 1rem 1.25rem; min-width: 180px; }}
.card b {{ font-size: 1.4rem; display: block; }}
</style>
</head>
<body>
<h1>eBay Dead Stock Revival Plan</h1>
<p>Generated for {today.isoformat()} · Fees {config.fee_percent:g}% + {format_money(config.fixed_fee_cents)}
· Profit floor: cost + {config.min_margin_percent:g}% after fees</p>
<div class="cards">
<div class="card">Listings<b>{data['total_listings']}</b>{data['total_units']} units</div>
<div class="card">Capital tied up<b>{format_money(data['capital_tied_cents'])}</b></div>
<div class="card">Dead + Clearance<b>{format_money(data['dead_clearance_capital_cents'])}</b>{data['dead_clearance_percent']:.1f}% of capital</div>
<div class="card">Average health<b>{data['average_health']}/100</b>avg age {data['average_age_days']} days</div>
</div>
<h2>Aging buckets</h2>
<table><tr><th>Bucket</th><th>Listings</th><th>Capital tied up</th></tr>{bucket_rows}</table>
<h2>Prioritized action plan</h2>
<table><tr><th>Rank</th><th>When</th><th>SKU</th><th>Bucket</th><th>Action</th>
<th>Now</th><th>Suggested</th><th>Floor</th><th>Capital tied</th></tr>{plan_rows}</table>
</body>
</html>
"""
