"""Administrator, supervisor and cashier roles."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("RETAIL_POS_DATA_DIR", tempfile.mkdtemp())

from pos import database as db


class RoleDatabase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(db, "DB_PATH", Path(self.tmp.name) / "pos.db")
        self.db_patch.start()
        db.reset_login_failures()
        db.initialize()
        db.create_user("sara", "supervisor1", "supervisor")
        db.create_user("ali", "cashier123", "cashier")
        db.create_user("omar", "cashier456", "cashier")
        self.pid = db.save_product(None, "role-1", "Tea", "", 5, 10, 50, None, "admin")

    def tearDown(self):
        self.db_patch.stop()
        self.tmp.cleanup()
        db.reset_login_failures()


class SupervisorAccountTests(RoleDatabase):
    def test_supervisor_can_sign_in_and_unknown_roles_are_refused(self):
        self.assertEqual(db.verify_login("sara", "supervisor1")["role"], "supervisor")
        with self.assertRaises(ValueError):
            db.create_user("boss", "password123", "owner")

    def test_older_database_is_upgraded_to_accept_supervisors(self):
        old = Path(self.tmp.name) / "old.db"
        conn = sqlite3.connect(old)  # closed explicitly: Windows cannot delete a file that is still open
        with conn:
            conn.execute("""CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'cashier' CHECK(role IN ('admin','cashier')),
                active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            conn.execute("INSERT INTO users(username,password_hash,role) VALUES('ali','x$y','cashier')")
        conn.close()
        with patch.object(db, "DB_PATH", old):
            db.initialize()
            db.create_user("sara", "supervisor1", "supervisor")
            roles = {row["username"]: row["role"] for row in db.list_users()}
        self.assertEqual(roles["ali"], "cashier")
        self.assertEqual(roles["sara"], "supervisor")


class CashierDashboardTests(RoleDatabase):
    def _sell(self, cashier, qty):
        db.open_cash_shift(cashier, 100)
        lines = [{"product_id": self.pid, "qty": qty, "price": 10}]
        quote = db.quote_sale(lines, cashier)
        db.create_sale(lines, "Card", cashier, 0, expected_lines=[line["line_total"] for line in quote["lines"]])

    def test_cashier_dashboard_shows_only_their_own_sales(self):
        self._sell("ali", 2)
        self._sell("omar", 5)
        today, count, _, _, recent = db.dashboard_data(cashier="ali")
        self.assertEqual((today, count), (20, 1))
        self.assertEqual({row["cashier"] for row in recent}, {"ali"})
        today, count, _, _, recent = db.dashboard_data()
        self.assertEqual((today, count, len(recent)), (70, 2, 2))


class SupervisorApprovalTests(RoleDatabase):
    def test_supervisor_approves_a_cashier_price_override(self):
        token = db.approve_price_override("ali", self.pid, 1, 8, "damaged box", "sara", "supervisor1", regular_price=10)
        cart = [{"product_id": self.pid, "qty": 1, "price": 10, "override_price": 8, "override_approval": token}]
        quote = db.quote_sale(cart, "ali")
        self.assertEqual(quote["total"], 8)
        self.assertEqual(quote["lines"][0]["adjustment"], "Supervisor-approved price override")

    def test_supervisor_changes_a_price_at_their_own_register_without_approval(self):
        quote = db.quote_sale([{"product_id": self.pid, "qty": 1, "price": 10, "override_price": 9}], "sara")
        self.assertEqual(quote["total"], 9)
        self.assertEqual(quote["lines"][0]["adjustment"], "Supervisor price override")

    def test_cashier_cannot_approve_and_supervisor_cannot_approve_own_request(self):
        with self.assertRaisesRegex(ValueError, "administrator or supervisor"):
            db.approve_price_override("ali", self.pid, 1, 8, "x", "omar", "cashier456", regular_price=10)
        with self.assertRaises(ValueError):
            db.approve_price_override("sara", self.pid, 1, 8, "x", "sara", "supervisor1", regular_price=10)

    def test_supervisor_approves_a_cashier_refund(self):
        sale_id, _, _ = db.create_sale([{"product_id": self.pid, "qty": 2, "price": 10}], "Card", "ali")
        item_id = db.sale_detail(sale_id)[1][0]["id"]
        quote = db.quote_return(item_id, 1, cashier_scope="ali")
        return_id, refund = db.process_approved_return(item_id, 1, True, "ali", "wrong size", "Card", "sara", "supervisor1",
                                                       quote["refund"], quote["returned_quantity"])
        self.assertEqual(refund, 10)
        self.assertEqual(db.list_returns(1)[0]["approved_by"], "sara")


if __name__ == "__main__":
    unittest.main()
