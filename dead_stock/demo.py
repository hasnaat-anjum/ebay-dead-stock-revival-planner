"""Realistic demo dataset: 14 listings across every aging bucket.

Dates are generated relative to ``today`` so the demo always shows the
same buckets, diagnoses and capital numbers whenever it is run.
"""

from __future__ import annotations

from datetime import date, timedelta

from .models import Listing

# sku, title, category, price, cost, qty, views, watchers, sales,
# age_days, days_since_last_sale (None = never), photo_count
_ROWS = [
    ("DS-001", "Wireless Bluetooth Earbuds with Charging Case", "Consumer Electronics",
     "39.99", "18.00", 20, 420, 38, 25, 12, 1, 8),
    ("DS-002", "MagSafe Compatible Clear Phone Case iPhone 15", "Cell Phones & Accessories",
     "19.99", "6.00", 50, 30, 1, 0, 20, None, 3),
    ("DS-003", "LED Strip Lights 5m RGB Remote Control", "Home & Garden",
     "24.99", "9.00", 15, 300, 20, 18, 8, 0, 7),
    ("DS-004", "Vintage Denim Jacket Size M Washed Blue", "Clothing & Accessories",
     "59.99", "22.00", 3, 640, 28, 0, 45, None, 6),
    ("DS-005", "Hot-Swap Mechanical Keyboard RGB Brown Switches", "Computers & Tablets",
     "89.99", "48.00", 8, 900, 2, 0, 52, None, 5),
    ("DS-006", "Resistance Bands Set of 5 with Carry Bag", "Sporting Goods",
     "29.99", "11.00", 60, 120, 1, 10, 40, 6, 6),
    ("DS-007", "Set of 4 Ceramic Plant Pots with Drainage", "Home & Garden",
     "34.99", "14.00", 12, 18, 0, 0, 75, None, 2),
    ("DS-008", "Retro USB Game Controller for PC and Emulators", "Video Games",
     "74.99", "35.00", 5, 800, 41, 0, 68, None, 6),
    ("DS-009", "Pro Non-Slip Yoga Mat 6mm Extra Thick", "Sporting Goods",
     "44.99", "17.00", 45, 700, 12, 8, 80, 21, 5),
    ("DS-010", "Handmade Full-Grain Leather Wallet Bifold", "Clothing & Accessories",
     "36.99", "30.00", 10, 40, 1, 0, 120, None, 2),
    ("DS-011", "Refurbished Noise-Cancelling Headphones Over-Ear", "Consumer Electronics",
     "54.99", "40.00", 6, 1200, 9, 1, 135, 90, 4),
    ("DS-012", "Electric Scooter Helmet with LED Rear Light", "Sporting Goods",
     "119.99", "62.00", 18, 950, 22, 4, 150, 48, 6),
    ("DS-013", "Board Game Expansion Pack Sealed English Edition", "Toys & Hobbies",
     "49.99", "20.00", 9, 25, 0, 0, 210, None, 1),
    ("DS-014", "Designer Sunglasses Polarized UV400 with Case", "Clothing & Accessories",
     "149.99", "70.00", 7, 2100, 85, 0, 240, None, 8),
]


def demo_listings(today: date) -> list[Listing]:
    from .money import parse_money

    listings = []
    for sku, title, category, price, cost, qty, views, watchers, sales, age, last_sale, photos in _ROWS:
        listings.append(
            Listing(
                sku=sku,
                title=title,
                channel="eBay",
                category=category,
                price_cents=parse_money(price),
                cost_cents=parse_money(cost),
                quantity=qty,
                views=views,
                watchers=watchers,
                sales=sales,
                listed_date=today - timedelta(days=age),
                last_sale_date=(today - timedelta(days=last_sale)) if last_sale is not None else None,
                photo_count=photos,
            )
        )
    return listings
