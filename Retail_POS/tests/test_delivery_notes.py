"""Delivery notes (bon de livraison): goods arriving at the store, received by a supervisor or administrator."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("RETAIL_POS_DATA_DIR", tempfile.mkdtemp(prefix="retailpos_tests_"))
from pos import database as db  # noqa: E402


class DeliveryNoteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, "DB_PATH", Path(self.tmp.name) / "pos.db")
        self.patch.start()
        db.initialize()
        self.depot = db.create_supplier("Depot")
        self.other = db.create_supplier("Water supplier")
        self.pid = db.save_product(None, "6111", "Water 1.5L", "Drinks", 3, 6, 0, None, "admin")

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def receive(self, supplier, note, qty=12):
        return db.receive_purchase(supplier, [{"product_id": self.pid, "quantity": qty, "unit_cost": 3}], "super1",
                                   delivery_note=note)

    def stock(self):
        return db.product_sale_status("6111")["stock"]

    def test_note_number_is_kept_and_stock_goes_up(self):
        self.receive(self.depot, " BL-0042 ")
        self.assertEqual(self.stock(), 12)
        note = db.list_delivery_notes()[0]
        self.assertEqual((note["delivery_note"], note["supplier_name"], note["line_count"]), ("BL-0042", "Depot", 1))

    @unittest.skipUnless(hasattr(__import__("time"), "tzset"), "changing the time zone in a test needs time.tzset (not on Windows)")
    def test_received_time_is_local(self):
        import time
        old = os.environ.get("TZ")
        os.environ["TZ"] = "Etc/GMT-1"  # UTC+1, as in Morocco
        time.tzset()
        try:
            self.receive(self.depot, "BL-9")
            note = db.list_delivery_notes()[0]
            with db.connect() as conn:
                stored = conn.execute("SELECT created_at FROM purchases WHERE id=?", (note["id"],)).fetchone()[0]
            from datetime import datetime, timedelta
            self.assertEqual(datetime.fromisoformat(note["received_at"]),
                             datetime.fromisoformat(stored) + timedelta(hours=1))
        finally:
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            time.tzset()

    def test_same_note_twice_for_same_supplier_is_refused(self):
        self.receive(self.depot, "BL-7")
        with self.assertRaisesRegex(ValueError, "already received"):
            self.receive(self.depot, "bl-7")
        self.assertEqual(self.stock(), 12)

    def test_same_number_other_supplier_is_fine(self):
        self.receive(self.depot, "BL-7")
        self.receive(self.other, "BL-7")
        self.assertEqual(self.stock(), 24)

    def test_supplier_names_for_the_delivery_screen(self):
        self.assertEqual([(s["id"], s["name"]) for s in db.supplier_names()], [(self.depot, "Depot"), (self.other, "Water supplier")])

    def test_plain_purchase_has_empty_note_and_is_not_listed(self):
        db.receive_purchase(self.depot, [{"product_id": self.pid, "quantity": 1, "unit_cost": 3}], "admin")
        self.assertEqual(db.list_purchases()[0]["delivery_note"], "")
        self.assertEqual(db.list_delivery_notes(), [])


class DeliveryNoteServerTests(unittest.TestCase):
    def setUp(self):
        try:
            import fastapi  # noqa: F401
        except ImportError:
            self.skipTest("fastapi is not installed")
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, "DB_PATH", Path(self.tmp.name) / "pos.db")
        self.patch.start()
        db.initialize()
        self.depot = db.create_supplier("Depot")
        self.pid = db.save_product(None, "6111", "Water 1.5L", "Drinks", 3, 6, 0, None, "admin")
        from server import api
        self.api = api

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_supervisor_can_receive_but_cashier_cannot(self):
        from fastapi import HTTPException
        body = self.api.DeliveryNoteBody(supplier_id=self.depot, delivery_note="BL-1",
                                         lines=[{"product_id": self.pid, "quantity": 5, "unit_cost": 3}])
        with self.assertRaises(HTTPException) as refused:
            self.api.manager_user({"username": "c", "role": "cashier"})
        self.assertEqual(refused.exception.status_code, 403)
        result = self.api.delivery_note_receive(body, {"username": "super1", "role": "supervisor"})
        self.assertEqual(result["total"], 15)
        self.assertEqual(self.api.delivery_notes(100, {"username": "super1", "role": "supervisor"})[0]["delivery_note"], "BL-1")

    def test_note_number_is_required_on_the_delivery_route(self):
        from fastapi import HTTPException
        body = self.api.DeliveryNoteBody(supplier_id=self.depot, delivery_note="  ",
                                         lines=[{"product_id": self.pid, "quantity": 5, "unit_cost": 3}])
        with self.assertRaises(HTTPException) as refused:
            self.api.delivery_note_receive(body, {"username": "super1", "role": "supervisor"})
        self.assertEqual(refused.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
