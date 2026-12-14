import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from dead_stock.csv_io import normalize_header, parse_csv_text, parse_date
from dead_stock.models import Listing
from dead_stock.store import Store

SELLER_HUB_CSV = """Custom Label,Item Title,Current Price,Unit Cost,Quantity Available,Total Views,Watchers,Units Sold,Start Date,Category
ABC-1,Blue Widget,$39.99,18.00,20,420,38,25,2026-12-02,Widgets
ABC-2,Red Gadget,19.99,6.00,50,30,1,0,11/24/2026,Gadgets
"""

CANONICAL_CSV = """sku,title,channel,price,cost,quantity,views,watchers,sales,listed_date,photo_count
X-1,Thing,eBay,10.00,4.00,3,100,5,2,2026-01-15,6
X-1,Thing Updated,eBay,12.00,4.50,2,150,7,3,2026-01-15,7
X-1,Thing on Etsy,Etsy,12.00,4.50,2,150,7,3,2026-01-15,7
"""


def sample_listing(sku="A-1", channel="eBay", price=1000):
    return Listing(sku=sku, title="Item", channel=channel, price_cents=price,
                   cost_cents=400, listed_date=date(2026, 1, 1))


class CsvImportTests(unittest.TestCase):
    def test_seller_hub_aliases(self):
        result = parse_csv_text(SELLER_HUB_CSV)
        self.assertEqual(result.skipped, 0)
        self.assertEqual(len(result.listings), 2)
        first = result.listings[0]
        self.assertEqual(first.sku, "ABC-1")
        self.assertEqual(first.price_cents, 3999)
        self.assertEqual(first.cost_cents, 1800)
        self.assertEqual(first.quantity, 20)
        self.assertEqual(first.views, 420)
        self.assertEqual(first.sales, 25)
        self.assertEqual(first.listed_date, date(2026, 12, 2))
        self.assertEqual(first.channel, "eBay")  # default

    def test_us_date_format(self):
        result = parse_csv_text(SELLER_HUB_CSV)
        self.assertEqual(result.listings[1].listed_date, date(2026, 11, 24))

    def test_dedup_same_sku_channel_last_wins(self):
        result = parse_csv_text(CANONICAL_CSV)
        self.assertEqual(len(result.listings), 2)  # eBay + Etsy
        ebay = [i for i in result.listings if i.channel == "eBay"][0]
        self.assertEqual(ebay.title, "Thing Updated")
        self.assertEqual(ebay.price_cents, 1200)

    def test_bad_rows_skipped_and_counted(self):
        text = (
            "sku,title,price,cost,listed_date\n"
            "OK-1,Good,10.00,4.00,2026-01-01\n"
            "BAD-1,Bad Price,not-a-price,4.00,2026-01-01\n"
            ",No SKU,10.00,4.00,2026-01-01\n"
            "BAD-2,Bad Date,10.00,4.00,whenever\n"
            "\n"
            "OK-2,Also Good,20.00,8.00,2026-02-01\n"
        )
        result = parse_csv_text(text)
        self.assertEqual([i.sku for i in result.listings], ["OK-1", "OK-2"])
        self.assertEqual(result.skipped, 3)
        self.assertEqual(len(result.errors), 3)

    def test_missing_required_column_raises(self):
        with self.assertRaises(ValueError):
            parse_csv_text("sku,title\nA-1,Thing\n")

    def test_defaults_for_optional_columns(self):
        result = parse_csv_text("sku,title,price,listed_date\nA-1,Thing,9.99,2026-01-01\n")
        item = result.listings[0]
        self.assertEqual(item.cost_cents, 0)
        self.assertEqual(item.quantity, 1)
        self.assertEqual(item.channel, "eBay")
        self.assertIsNone(item.photo_count)

    def test_money_with_commas_in_csv(self):
        result = parse_csv_text(
            'sku,title,price,cost,listed_date\nA-1,Thing,"$1,234.56","$500.00",2026-01-01\n'
        )
        self.assertEqual(result.listings[0].price_cents, 123456)

    def test_normalize_header(self):
        self.assertEqual(normalize_header("Custom Label (SKU)"), "customlabelsku")
        self.assertEqual(normalize_header("  Current Price "), "currentprice")

    def test_parse_date_formats(self):
        self.assertEqual(parse_date("2026-12-14"), date(2026, 12, 14))
        self.assertEqual(parse_date("12/14/2026"), date(2026, 12, 14))
        self.assertEqual(parse_date("14-Dec-2026"), date(2026, 12, 14))
        with self.assertRaises(ValueError):
            parse_date("next Tuesday")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "store.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_loads_empty(self):
        store = Store(self.path).load()
        self.assertEqual(store.listings, [])
        self.assertEqual(store.history, [])

    def test_save_load_roundtrip(self):
        store = Store(self.path)
        store.upsert_many([sample_listing()])
        store.record("import", "test import")
        store.save()
        loaded = Store(self.path).load()
        self.assertEqual(len(loaded.listings), 1)
        self.assertEqual(loaded.listings[0].sku, "A-1")
        self.assertEqual(loaded.history[0]["event"], "import")
        self.assertIn("timestamp", loaded.history[0])

    def test_backup_created_on_second_save(self):
        store = Store(self.path)
        store.upsert_many([sample_listing(price=1000)])
        store.save()
        store.upsert_many([sample_listing(price=2000)])
        store.save()
        backup = json.loads(store.backup_path.read_text(encoding="utf-8"))
        self.assertEqual(backup["listings"][0]["price_cents"], 1000)
        current = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(current["listings"][0]["price_cents"], 2000)

    def test_no_temp_files_left_after_save(self):
        store = Store(self.path)
        store.upsert_many([sample_listing()])
        store.save()
        leftovers = [p.name for p in Path(self.tmp.name).iterdir() if p.suffix == ".tmp"]
        self.assertEqual(leftovers, [])

    def test_corrupt_main_falls_back_to_backup(self):
        store = Store(self.path)
        store.upsert_many([sample_listing()])
        store.save()
        store.save()  # creates .bak
        self.path.write_text("{not json", encoding="utf-8")
        loaded = Store(self.path).load()
        self.assertEqual(len(loaded.listings), 1)

    def test_upsert_added_vs_updated_case_insensitive(self):
        store = Store(self.path)
        self.assertEqual(store.upsert_many([sample_listing()]), (1, 0))
        self.assertEqual(store.upsert_many([sample_listing(sku="a-1", price=2222)]), (0, 1))
        self.assertEqual(len(store.listings), 1)
        self.assertEqual(store.listings[0].price_cents, 2222)
        # Same SKU on another channel is a different listing.
        self.assertEqual(store.upsert_many([sample_listing(channel="Etsy")]), (1, 0))

    def test_listing_validation(self):
        with self.assertRaises(ValueError):
            sample_listing(sku="  ")
        with self.assertRaises(ValueError):
            Listing(sku="A", title="T", price_cents=-1, cost_cents=0,
                    listed_date=date(2026, 1, 1))


if __name__ == "__main__":
    unittest.main()
