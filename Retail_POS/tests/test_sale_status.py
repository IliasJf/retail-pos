"""Why a scanned product cannot be sold, and fixing it from the till."""
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("RETAIL_POS_DATA_DIR", tempfile.mkdtemp(prefix="retailpos_tests_"))
from pos import database as db  # noqa: E402
from pos.scale_barcodes import build_scale_barcode  # noqa: E402


class SaleStatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, "DB_PATH", Path(self.tmp.name) / "pos.db")
        self.patch.start()
        db.initialize()
        db.reset_login_failures()
        db.create_user("cashier1", "password123", "cashier")
        db.create_user("super1", "password123", "supervisor")
        self.pid = db.save_product(None, "6111", "Bulut 1.5L", "Home", 15, 23.80, 10, None, "admin", tax_rate=20)

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_unknown_code(self):
        self.assertEqual(db.product_sale_status("9999")["found"], False)

    def test_sellable_product_shows_price_tax_stock_and_offers(self):
        today = date.today().isoformat()
        db.save_promotion(dict(product_id=self.pid, name="2 for 40", starts_on=today, ends_on=today, kind="bundle",
                               value=40, bundle_qty=2, coupon="", members_only=False), "admin")
        status = db.product_sale_status("6111")
        self.assertTrue(status["found"] and status["sellable"])
        self.assertEqual((status["product"]["name"], status["product"]["price"], status["tax_rate"], status["stock"]),
                         ("Bulut 1.5L", 23.80, 20.0, 10.0))
        self.assertEqual([offer["name"] for offer in status["promotions"]], ["2 for 40"])

    def test_switched_off_product_is_found_with_the_reason(self):
        db.delete_product(self.pid)  # the Products page "removes" by switching off
        self.assertIsNone(db.find_product_by_barcode("6111"))
        status = db.product_sale_status("6111")
        self.assertEqual((status["found"], status["problems"]), (True, ["switched_off"]))

    def test_no_stock(self):
        db.adjust_stock(self.pid, -10, "count", "admin")
        self.assertEqual(db.product_sale_status("6111")["problems"], ["no_stock"])

    def test_everything_expired(self):
        pid = db.save_product(None, "7000", "Yaourt", "Dairy", 1, 2.5, 0, None, "admin")
        supplier = db.create_supplier("Centrale")
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        db.receive_purchase(supplier, [{"product_id": pid, "quantity": 6, "unit_cost": 1, "expiry_date": yesterday}], "admin")
        status = db.product_sale_status("7000")
        self.assertEqual((status["problems"], status["stock"], status["sellable_quantity"], status["expired_quantity"]),
                         (["expired"], 6.0, 0.0, 6.0))
        self.assertEqual(db.find_product_by_barcode("7000")["expired_quantity"], 6.0)

    def test_pack_barcode_and_scale_label_are_recognised(self):
        unit = db.save_product_unit(self.pid, "pack6", 6, "6111-6", "admin")
        self.assertTrue(unit)
        self.assertEqual(db.product_sale_status("6111-6")["product"]["id"], self.pid)
        weighed = db.save_product(None, "2100123000000", "Tomates", "Veg", 4, 7.95, 50, None, "admin",
                                  scale_code="00123", base_unit="kg")
        self.assertEqual(db.product_sale_status(build_scale_barcode("20", "00123", 1235))["product"]["id"], weighed)

    def test_manager_switches_a_product_back_on_at_the_till(self):
        db.delete_product(self.pid)
        db.fix_product_for_sale(self.pid, "switch_on", "super1")
        self.assertIsNotNone(db.find_product_by_barcode("6111"))
        self.assertIn("switched back on", db.activity_log(1)[0]["details"])

    def test_cashier_needs_a_different_manager(self):
        db.delete_product(self.pid)
        with self.assertRaisesRegex(ValueError, "different active administrator or supervisor"):
            db.fix_product_for_sale(self.pid, "switch_on", "cashier1")
        with self.assertRaisesRegex(ValueError, "different active administrator or supervisor"):
            db.fix_product_for_sale(self.pid, "switch_on", "cashier1", approver="cashier1", password="password123")
        with self.assertRaisesRegex(ValueError, "different active administrator or supervisor"):
            db.fix_product_for_sale(self.pid, "switch_on", "cashier1", approver="super1", password="wrong")
        result = db.fix_product_for_sale(self.pid, "switch_on", "cashier1", approver="super1", password="password123")
        self.assertEqual(result["approved_by"], "super1")
        entry = db.activity_log(1)[0]
        self.assertEqual((entry["username"], entry["action"]), ("cashier1", "SALE_FIX"))
        self.assertIn("approved by super1", entry["details"])

    def test_correct_the_stock_then_sell(self):
        db.adjust_stock(self.pid, -10, "count", "admin")
        with self.assertRaisesRegex(ValueError, "zero or more"):
            db.fix_product_for_sale(self.pid, "set_stock", "super1", quantity=-1)
        db.fix_product_for_sale(self.pid, "set_stock", "super1", quantity=4)
        status = db.product_sale_status("6111")
        self.assertEqual((status["stock"], status["problems"]), (4.0, []))
        db.open_cash_shift("super1", 0)
        lines = [{"product_id": self.pid, "qty": 4, "price": 23.80}]
        quote = db.quote_sale(lines, "super1")
        db.create_sale(lines, "Card", "super1", 0, expected_lines=[line["line_total"] for line in quote["lines"]])
        self.assertEqual(db.product_sale_status("6111")["problems"], ["no_stock"])
        with closing(sqlite3.connect(db.DB_PATH)) as raw:
            batches = raw.execute("SELECT COALESCE(SUM(quantity_remaining),0) FROM product_batches WHERE product_id=?", (self.pid,)).fetchone()[0]
        self.assertEqual(batches, 0)

    def test_lowering_the_stock_removes_expired_batches_first(self):
        supplier = db.create_supplier("Centrale")
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        db.receive_purchase(supplier, [{"product_id": self.pid, "quantity": 5, "unit_cost": 15, "expiry_date": yesterday}], "admin")
        self.assertEqual(db.product_sale_status("6111")["expired_quantity"], 5.0)
        db.fix_product_for_sale(self.pid, "set_stock", "super1", quantity=10)
        status = db.product_sale_status("6111")
        self.assertEqual((status["stock"], status["expired_quantity"], status["sellable_quantity"]), (10.0, 0.0, 10.0))


class SaleFixServerTests(unittest.TestCase):
    def setUp(self):
        try:
            import fastapi  # noqa: F401
        except ImportError:
            self.skipTest("fastapi is not installed")
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, "DB_PATH", Path(self.tmp.name) / "pos.db")
        self.patch.start()
        db.initialize()
        db.reset_login_failures()
        db.create_user("cashier1", "password123", "cashier")
        db.create_user("super1", "password123", "supervisor")
        self.pid = db.save_product(None, "6111", "Bulut 1.5L", "Home", 15, 23.80, 10, None, "admin")
        db.delete_product(self.pid)
        # Calls the route functions directly, so the test needs no HTTP client package.
        from server import api
        self.api = api

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_routes_come_before_the_product_id_route(self):
        paths = [route.path for route in self.api.app.routes]
        self.assertLess(paths.index("/products/sale-status"), paths.index("/products/{product_id}"))

    def test_server_applies_the_same_rules(self):
        from fastapi import HTTPException
        cashier = {"username": "cashier1", "role": "cashier"}
        status = self.api.product_sale_status("6111", cashier)
        self.assertEqual(status["problems"], ["switched_off"])
        with self.assertRaises(HTTPException) as refused:
            self.api.product_sale_fix(self.pid, self.api.SaleFixBody(action="switch_on"), cashier)
        self.assertEqual(refused.exception.status_code, 400)
        approved = self.api.product_sale_fix(
            self.pid, self.api.SaleFixBody(action="switch_on", approver="super1", password="password123"), cashier)
        self.assertEqual(approved["approved_by"], "super1")


if __name__ == "__main__":
    unittest.main()
