"""Exact money handling.

All money inside the planner is stored as integer cents.  Floats are never
used for prices, costs, fees or profit, so a suggested price can be checked
to the cent against the profit floor.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

_MONEY_RE = re.compile(r"^-?\$?\s*-?[\d,]*\.?\d*$")


def parse_money(value) -> int:
    """Parse a money value into integer cents.

    Accepts ``"39.99"``, ``"$1,234.56"``, ``"12"``, ``12.5`` (dollars),
    and integer cents only when passed via :func:`cents` explicitly --
    a bare ``int`` here is treated as whole dollars, matching CSV input
    where a price column contains dollars.

    Raises ``ValueError`` for anything unparseable.
    """
    if isinstance(value, bool):
        raise ValueError(f"invalid money value: {value!r}")
    if isinstance(value, int):
        return value * 100
    text = str(value).strip()
    if not text or not _MONEY_RE.match(text):
        raise ValueError(f"invalid money value: {value!r}")
    cleaned = text.replace("$", "").replace(",", "").strip()
    # Handle forms like "-$5.00" / "$-5.00" after symbol removal.
    cleaned = cleaned.replace(" ", "")
    if cleaned in {"", "-", ".", "-."}:
        raise ValueError(f"invalid money value: {value!r}")
    try:
        amount = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"invalid money value: {value!r}") from exc
    return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def format_money(cents: int) -> str:
    """Format integer cents as ``$1,234.56`` (``-$5.00`` when negative)."""
    sign = "-" if cents < 0 else ""
    dollars, remainder = divmod(abs(int(cents)), 100)
    return f"{sign}${dollars:,}.{remainder:02d}"


def format_money_plain(cents: int) -> str:
    """Format integer cents as ``1234.56`` for CSV cells."""
    sign = "-" if cents < 0 else ""
    dollars, remainder = divmod(abs(int(cents)), 100)
    return f"{sign}{dollars}.{remainder:02d}"


def percent_to_bps(percent) -> int:
    """Convert a percent such as ``13.25`` to basis points (``1325``)."""
    try:
        value = Decimal(str(percent))
    except InvalidOperation as exc:
        raise ValueError(f"invalid percent: {percent!r}") from exc
    if value < 0 or value >= 100:
        raise ValueError(f"percent must be in [0, 100): {percent!r}")
    return int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _round_half_up_ratio(numerator: int, denominator: int) -> int:
    """``round(numerator / denominator)`` with halves rounding up, exactly."""
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    if numerator >= 0:
        return (2 * numerator + denominator) // (2 * denominator)
    return -_round_half_up_ratio(-numerator, denominator)


def fee_cents(price_cents: int, fee_bps: int = 1325, fixed_fee_cents: int = 30) -> int:
    """Marketplace fee for one sale: percentage fee (rounded half-up to
    the nearest cent) plus the fixed per-order fee.

    Default is eBay's common final-value fee shape: 13.25% + $0.30.
    """
    if price_cents < 0:
        raise ValueError("price cannot be negative")
    percentage_part = _round_half_up_ratio(price_cents * fee_bps, 10_000)
    return percentage_part + fixed_fee_cents


def net_cents(price_cents: int, fee_bps: int = 1325, fixed_fee_cents: int = 30) -> int:
    """What the seller keeps from one sale after marketplace fees."""
    return price_cents - fee_cents(price_cents, fee_bps, fixed_fee_cents)


def profit_cents(
    price_cents: int,
    cost_cents: int,
    fee_bps: int = 1325,
    fixed_fee_cents: int = 30,
) -> int:
    """Per-unit profit after fees: net proceeds minus unit cost."""
    return net_cents(price_cents, fee_bps, fixed_fee_cents) - cost_cents


def floor_price_cents(
    cost_cents: int,
    fee_bps: int = 1325,
    fixed_fee_cents: int = 30,
    min_margin_bps: int = 1000,
) -> int:
    """Smallest price (in cents) whose net after fees is at least
    ``cost * (1 + min_margin)``.

    This is a gross-up: start from the closed-form estimate
    ``(target_net + fixed) / (1 - fee_rate)`` and then walk cent by cent
    to the exact smallest price satisfying the inequality, so fee
    rounding can never push the result one cent under the floor.
    """
    if cost_cents < 0:
        raise ValueError("cost cannot be negative")
    if fee_bps >= 10_000:
        raise ValueError("fee percent must be below 100%")
    # Target net, rounded up so the margin is never shaved by rounding.
    target_net = -(-cost_cents * (10_000 + min_margin_bps) // 10_000)
    if target_net == 0 and fixed_fee_cents == 0:
        return 0
    estimate = -(-(target_net + fixed_fee_cents) * 10_000 // (10_000 - fee_bps))
    price = max(estimate, 0)
    # Fee rounding can shift the true answer by a cent or two either way.
    while price > 0 and net_cents(price - 1, fee_bps, fixed_fee_cents) >= target_net:
        price -= 1
    while net_cents(price, fee_bps, fixed_fee_cents) < target_net:
        price += 1
    return price
