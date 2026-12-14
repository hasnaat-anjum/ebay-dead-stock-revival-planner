"""Listing and configuration models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .money import percent_to_bps

# Markdown ladder by aging bucket (percent off current price).
# Deliberately gentle for Watch and aggressive only for Clearance:
# a small early nudge usually beats a panic cut months later.
DEFAULT_MARKDOWN_LADDER = {
    "Fresh": 0,
    "Watch": 5,
    "Stale": 10,
    "Dead": 15,
    "Clearance": 25,
}


@dataclass
class Config:
    """Fee / margin / scheduling settings.  Rates are basis points."""

    fee_bps: int = 1325  # 13.25%
    fixed_fee_cents: int = 30  # $0.30 per order
    min_margin_bps: int = 1000  # keep at least cost + 10% after fees
    actions_per_day: int = 20
    markdown_ladder: dict = field(default_factory=lambda: dict(DEFAULT_MARKDOWN_LADDER))

    @classmethod
    def from_percents(
        cls,
        fee_percent=13.25,
        fixed_fee_cents: int = 30,
        min_margin_percent=10,
        actions_per_day: int = 20,
    ) -> "Config":
        if actions_per_day < 1:
            raise ValueError("actions_per_day must be at least 1")
        return cls(
            fee_bps=percent_to_bps(fee_percent),
            fixed_fee_cents=fixed_fee_cents,
            min_margin_bps=percent_to_bps(min_margin_percent),
            actions_per_day=actions_per_day,
        )

    @property
    def fee_percent(self) -> float:
        return self.fee_bps / 100

    @property
    def min_margin_percent(self) -> float:
        return self.min_margin_bps / 100


@dataclass
class Listing:
    """One marketplace listing.  ``price_cents``/``cost_cents`` are
    integer cents; ``sales`` is units sold so far on this listing."""

    sku: str
    title: str
    price_cents: int
    cost_cents: int
    listed_date: date
    channel: str = "eBay"
    category: str = "Uncategorized"
    quantity: int = 1
    views: int = 0
    watchers: int = 0
    sales: int = 0
    last_sale_date: date | None = None
    photo_count: int | None = None

    def __post_init__(self):
        self.sku = str(self.sku).strip()
        self.title = str(self.title).strip()
        self.channel = str(self.channel or "eBay").strip() or "eBay"
        self.category = str(self.category or "Uncategorized").strip() or "Uncategorized"
        if not self.sku:
            raise ValueError("sku is required")
        if not self.title:
            raise ValueError("title is required")
        if self.price_cents < 0:
            raise ValueError("price cannot be negative")
        if self.cost_cents < 0:
            raise ValueError("cost cannot be negative")
        for name in ("quantity", "views", "watchers", "sales"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} cannot be negative")
        if self.photo_count is not None and self.photo_count < 0:
            raise ValueError("photo_count cannot be negative")

    @property
    def key(self) -> tuple[str, str]:
        """Dedup identity: same SKU on the same channel is one listing."""
        return (self.sku.lower(), self.channel.lower())

    @property
    def capital_tied_cents(self) -> int:
        """Cash locked in unsold stock: unit cost x quantity on hand."""
        return self.cost_cents * self.quantity

    def age_days(self, today: date) -> int:
        return max(0, (today - self.listed_date).days)

    def views_per_day(self, today: date) -> float:
        return self.views / max(1, self.age_days(today))

    @property
    def watcher_rate(self) -> float:
        return self.watchers / self.views if self.views else 0.0

    @property
    def sell_through(self) -> float:
        total = self.sales + self.quantity
        return self.sales / total if total else 0.0

    def to_dict(self) -> dict:
        return {
            "sku": self.sku,
            "title": self.title,
            "channel": self.channel,
            "category": self.category,
            "price_cents": self.price_cents,
            "cost_cents": self.cost_cents,
            "quantity": self.quantity,
            "views": self.views,
            "watchers": self.watchers,
            "sales": self.sales,
            "listed_date": self.listed_date.isoformat(),
            "last_sale_date": self.last_sale_date.isoformat() if self.last_sale_date else None,
            "photo_count": self.photo_count,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Listing":
        def parse_date(value):
            return date.fromisoformat(value) if value else None

        return cls(
            sku=data["sku"],
            title=data["title"],
            channel=data.get("channel", "eBay"),
            category=data.get("category", "Uncategorized"),
            price_cents=int(data["price_cents"]),
            cost_cents=int(data["cost_cents"]),
            quantity=int(data.get("quantity", 1)),
            views=int(data.get("views", 0)),
            watchers=int(data.get("watchers", 0)),
            sales=int(data.get("sales", 0)),
            listed_date=date.fromisoformat(data["listed_date"]),
            last_sale_date=parse_date(data.get("last_sale_date")),
            photo_count=data.get("photo_count"),
        )
