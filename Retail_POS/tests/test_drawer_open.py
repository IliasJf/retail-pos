"""Opening the cash drawer with no sale: a reason, approval for cashiers, and a count on the shift and Z report."""
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("RETAIL_POS_DATA_DIR", tempfile.mkdtemp(prefix="retailpos_tests_"))
from pos import database as db  # noqa: E402


class DrawerOpenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, "DB_PATH", Path(self.tmp.name) / "pos.db")
        self.patch.start()
        db.initialize()
        db.reset_login_failures()
        db.create_user("cashier1", "password123", "cashier")
        db.create_user("super1", "password123", "supervisor")

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_manager_opens_directly(self):
        result = db.record_drawer_open("super1", "supervisor", "Change for the safe")
        self.assertEqual(result["approved_by"], "super1")
        entry = db.activity_log(1)[0]
        self.assertEqual((entry["action"], entry["details"]), ("DRAWER_OPEN", "Change for the safe"))

    def test_cashier_needs_a_different_manager(self):
        with self.assertRaisesRegex(ValueError, "different active administrator or supervisor"):
            db.record_drawer_open("cashier1", "cashier", "Customer needs change")
        with self.assertRaisesRegex(ValueError, "different active administrator or supervisor"):
            db.record_drawer_open("cashier1", "cashier", "Customer needs change", "super1", "wrong-password")
        result = db.record_drawer_open("cashier1", "cashier", "Customer needs change", "super1", "password123")
        self.assertEqual(result["approved_by"], "super1")
        self.assertIn("approved by super1", db.activity_log(1)[0]["details"])

    def test_reason_required(self):
        with self.assertRaisesRegex(ValueError, "Enter why the drawer is opened."):
            db.record_drawer_open("super1", "supervisor", "   ")

    def test_counted_in_shift_summary(self):
        shift_id = db.open_cash_shift("super1", 100)
        db.record_drawer_open("super1", "supervisor", "Change")
        db.record_drawer_open("super1", "supervisor", "Change again")
        self.assertEqual(db.cash_shift_summary(shift_id)["drawer_opens"], 2)

    def test_no_shift_still_on_z_report(self):
        result = db.record_drawer_open("super1", "supervisor", "Checking the float")
        self.assertIsNone(result["shift_id"])
        self.assertEqual(db.get_z_report(date.today().isoformat())["drawer_opens"], 1)


class DrawerOpenServerTests(unittest.TestCase):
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
        db.create_user("super1", "password123", "supervisor")
        from server import api
        self.api = api

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_role_comes_from_the_signed_in_user(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as refused:
            self.api.drawer_open(self.api.DrawerOpenBody(reason="Change"), {"username": "cashier1", "role": "cashier"})
        self.assertEqual(refused.exception.status_code, 400)
        self.assertEqual(self.api.drawer_open(self.api.DrawerOpenBody(reason="Change"),
                                              {"username": "super1", "role": "supervisor"})["approved_by"], "super1")


if __name__ == "__main__":
    unittest.main()
