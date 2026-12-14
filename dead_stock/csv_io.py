"""CSV import with Seller-Hub-style header aliases."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from .models import Listing
from .money import parse_money

# Canonical field -> accepted header spellings (normalized: lowercase,
# non-alphanumerics removed).  Covers eBay Seller Hub exports and the
# column names sellers commonly use in their own spreadsheets.
HEADER_ALIASES = {
    "sku": ["sku", "customlabel", "customlabelsku", "itemsku", "seller sku".replace(" ", ""), "productsku"],
    "title": ["title", "itemtitle", "listingtitle", "producttitle", "name", "itemname"],
    "channel": ["channel", "marketplace", "site", "platform"],
    "category": ["category", "categoryname", "primarycategory"],
    "price": ["price", "currentprice", "startprice", "buyitnowprice", "binprice", "listingprice", "saleprice"],
    "cost": ["cost", "unitcost", "costprice", "purchaseprice", "buyprice", "cogs"],
    "quantity": ["quantity", "qty", "quantityavailable", "availablequantity", "stock", "inventory", "quantityonhand"],
    "views": ["views", "viewcount", "totalviews", "impressions"],
    "watchers": ["watchers", "watchercount", "watching", "totalwatchers"],
    "sales": ["sales", "unitssold", "quantitysold", "soldquantity", "totalsold", "sold"],
    "listed_date": ["listeddate", "startdate", "listingdate", "datelisted", "createddate", "listdate"],
    "last_sale_date": ["lastsaledate", "datelastsold", "lastsold"],
    "photo_count": ["photocount", "photos", "pictures", "imagecount", "images"],
}
_ALIAS_TO_FIELD = {
    alias: field for field, aliases in HEADER_ALIASES.items() for alias in aliases
}
# The canonical names themselves are always accepted.
for _field in HEADER_ALIASES:
    _ALIAS_TO_FIELD[_field.replace("_", "")] = _field

_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%d-%b-%Y", "%b %d, %Y", "%d/%m/%Y")


def normalize_header(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(header).strip().lower())


def parse_date(value) -> date:
    text = str(value).strip()
    # ISO datetime cells from some exports: keep the date part.
    if "T" in text:
        text = text.split("T", 1)[0]
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognized date: {value!r} (use YYYY-MM-DD)")


def _parse_int(value, default=None):
    text = str(value).strip().replace(",", "")
    if text == "":
        if default is not None:
            return default
        raise ValueError("missing integer value")
    return int(float(text)) if "." in text else int(text)


@dataclass
class ImportResult:
    listings: list[Listing]
    skipped: int
    errors: list[str]


def parse_csv_text(text: str) -> ImportResult:
    """Parse CSV text into listings; bad rows are skipped and counted.

    Required per row: sku, title, price, listed_date.  Cost defaults to
    0 (floor math then only protects fees), quantity to 1, channel to
    eBay.  Duplicate sku+channel rows in one file: the last one wins.
    """
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV file has no header row")
    field_map = {}
    for header in reader.fieldnames:
        field = _ALIAS_TO_FIELD.get(normalize_header(header))
        if field and field not in field_map:
            field_map[field] = header
    missing = [f for f in ("sku", "title", "price", "listed_date") if f not in field_map]
    if missing:
        raise ValueError(
            "CSV is missing required column(s): " + ", ".join(missing)
            + ". Accepted headers include e.g. SKU / Custom Label, Title, "
            "Current Price, Start Date."
        )

    by_key: dict[tuple[str, str], Listing] = {}
    skipped = 0
    errors: list[str] = []
    for line_number, row in enumerate(reader, start=2):
        def cell(field, default=""):
            header = field_map.get(field)
            value = row.get(header) if header else None
            return default if value is None else str(value).strip()

        if not any(str(v or "").strip() for v in row.values()):
            continue  # blank line, not a bad row
        try:
            photo_raw = cell("photo_count")
            last_sale_raw = cell("last_sale_date")
            listing = Listing(
                sku=cell("sku"),
                title=cell("title"),
                channel=cell("channel", "eBay") or "eBay",
                category=cell("category", "Uncategorized") or "Uncategorized",
                price_cents=parse_money(cell("price")),
                cost_cents=parse_money(cell("cost")) if cell("cost") else 0,
                quantity=_parse_int(cell("quantity"), default=1),
                views=_parse_int(cell("views"), default=0),
                watchers=_parse_int(cell("watchers"), default=0),
                sales=_parse_int(cell("sales"), default=0),
                listed_date=parse_date(cell("listed_date")),
                last_sale_date=parse_date(last_sale_raw) if last_sale_raw else None,
                photo_count=_parse_int(photo_raw) if photo_raw else None,
            )
        except (ValueError, TypeError) as exc:
            skipped += 1
            errors.append(f"line {line_number}: {exc}")
            continue
        by_key[listing.key] = listing
    return ImportResult(listings=list(by_key.values()), skipped=skipped, errors=errors)


def import_csv_file(path: str | Path) -> ImportResult:
    text = Path(path).read_text(encoding="utf-8-sig")
    return parse_csv_text(text)
