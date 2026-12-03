"""TVA (tax-inclusive prices) and currency display."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("RETAIL_POS_DATA_DIR", tempfile.mkdtemp())

from pos import database as db
from pos import receipts
from pos.pricing import tax_included


class TaxDatabase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(db, "DB_PATH", Path(self.tmp.name) / "pos.db")
        self.db_patch.start()
        db.reset_login_failures()
        db.initialize()
        receipts.configure_currency("$", after=False)

    def tearDown(self):
        receipts.configure_currency("$", after=False)
        self.db_patch.stop()
        self.tmp.cleanup()

    def product(self, barcode, price, rate, stock=10):
        return db.save_product(None, barcode, barcode.title(), "", 1, price, stock, None, "admin", tax_rate=rate)


class TaxCalculationTests(unittest.TestCase):
    def test_tax_is_extracted_from_a_tax_inclusive_price(self):
        self.assertEqual(tax_included(12.00, 20), 2.00)
        self.assertEqual(tax_included(10.70, 7), 0.70)
        self.assertEqual(tax_included(5.00, 0), 0.0)
        self.assertEqual(tax_included(1.00, 20), 0.17)


class SaleTaxTests(TaxDatabase):
    def test_quote_and_sale_record_tax_per_line_and_per_rate(self):
        a = self.product("water", 12.00, 20)
        b = self.product("bread", 10.70, 7)
        cart = [{"product_id": a, "qty": 1, "price": 12.00}, {"product_id": b, "qty": 1, "price": 10.70}]
        quote = db.quote_sale(cart, "admin")
        self.assertEqual(quote["total"], 22.70)
        self.assertEqual(quote["tax_total"], 2.70)
        self.assertEqual(quote["taxes"], [
            {"rate": 7.0, "net": 10.00, "tax": 0.70, "gross": 10.70},
            {"rate": 20.0, "net": 10.00, "tax": 2.00, "gross": 12.00},
        ])
        sale_id, total, _ = db.create_sale(cart, "Card", "admin", expected_lines=[12.00, 10.70])
        sale, items = db.sale_detail(sale_id)
        self.assertEqual(sale["tax_total"], 2.70)
        self.assertEqual([(i["tax_rate"], i["tax_amount"]) for i in items], [(20, 2.00), (7, 0.70)])

    def test_tax_uses_the_discounted_line_total(self):
        pid = self.product("cola", 12.00, 20)
        today = db.get_z_report()["business_date"]
        db.save_promotion(dict(product_id=pid, name="Half", starts_on=today, ends_on=today, kind="percent",
                               value=50, bundle_qty=1, coupon="", members_only=False), "admin")
        quote = db.quote_sale([{"product_id": pid, "qty": 1, "price": 12.00}], "admin")
        self.assertEqual(quote["lines"][0]["line_total"], 6.00)
        self.assertEqual(quote["tax_total"], 1.00)

    def test_product_tax_rate_is_validated_and_kept_on_edit(self):
        with self.assertRaises(ValueError):
            self.product("bad", 5, 100)
        with self.assertRaises(ValueError):
            self.product("bad2", 5, -1)
        pid = self.product("milk", 5, 7)
        db.save_product(pid, "milk", "Milk 1L", "", 1, 5.5, 10, None, "admin")
        self.assertEqual(db.get_product(pid)["tax_rate"], 7)

    def test_new_products_use_the_default_tax_rate_setting(self):
        db.set_setting("default_tax_rate", "20")
        pid = db.save_product(None, "soap", "Soap", "", 1, 3, 5, None, "admin")
        self.assertEqual(db.get_product(pid)["tax_rate"], 20)

    def test_z_report_shows_tax_by_rate_net_of_refunds(self):
        pid = self.product("juice", 12.00, 20)
        sale_id, _, _ = db.create_sale([{"product_id": pid, "qty": 2, "price": 12.00}], "Card", "admin")
        item_id = db.sale_detail(sale_id)[1][0]["id"]
        db.process_return(item_id, 1, True, "admin", "damaged", "Card")
        report = db.get_z_report()
        self.assertEqual(report["taxes"], [{"rate": 20.0, "sales_gross": 24.00, "sales_tax": 4.00,
                                            "refund_gross": 12.00, "refund_tax": 2.00, "net_tax": 2.00}])


class ReceiptTests(TaxDatabase):
    def test_receipt_shows_store_tax_id_address_and_tax_breakdown(self):
        db.set_setting("store_name", "Hanout Salam")
        db.set_setting("store_address", "12 Rue Atlas, Casablanca")
        db.set_setting("tax_id", "ICE 001234567000089")
        pid = self.product("tea", 12.00, 20)
        sale_id, _, _ = db.create_sale([{"product_id": pid, "qty": 1, "price": 12.00}], "Cash", "admin", 20)
        sale, items = db.sale_detail(sale_id)
        text = receipts.format_receipt(sale, items, "RECEIPT", "Thanks", duplicate=True)
        self.assertIn("Hanout Salam", text)
        self.assertIn("12 Rue Atlas, Casablanca", text)
        self.assertIn("ICE 001234567000089", text)
        self.assertRegex(text, r"TVA 20%\s+10\.00\s+2\.00")

    def test_money_follows_the_currency_setting(self):
        self.assertEqual(receipts.money(1234.5), "$1,234.50")
        receipts.configure_currency("DH", after=True)
        self.assertEqual(receipts.money(1234.5), "1,234.50 DH")
        self.assertEqual(receipts.currency_symbol(), "DH")

    def test_sale_stores_the_configured_currency_code(self):
        db.set_setting("currency", "MAD")
        pid = self.product("dates", 30, 0)
        sale_id, _, _ = db.create_sale([{"product_id": pid, "qty": 1, "price": 30}], "Card", "admin")
        self.assertEqual(db.sale_detail(sale_id)[0]["currency"], "MAD")


if __name__ == "__main__":
    unittest.main()
