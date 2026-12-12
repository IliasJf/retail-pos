"""Regression tests for the security and money fixes from the December 2026 review."""
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("RETAIL_POS_DATA_DIR", tempfile.mkdtemp())

from pos import database as db
from pos.pricing import line_total
from pos.promotions import best_offer
from server.sessions import SessionStore

ROOT = Path(__file__).resolve().parents[1]


class FreshDatabase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(db, "DB_PATH", Path(self.tmp.name) / "pos.db")
        self.db_patch.start()
        db.reset_login_failures()
        db.initialize()

    def tearDown(self):
        self.db_patch.stop()
        self.tmp.cleanup()
        db.reset_login_failures()


class SessionStoreTests(unittest.TestCase):
    def setUp(self):
        self.clock = [1000.0]
        self.store = SessionStore(idle_seconds=60, max_seconds=300, clock=lambda: self.clock[0])

    def test_session_expires_after_idle_time(self):
        token = self.store.create({"id": 1, "username": "ali", "role": "cashier"})
        self.clock[0] += 59
        self.assertIsNotNone(self.store.get(token))
        self.clock[0] += 61
        self.assertIsNone(self.store.get(token))

    def test_session_expires_after_max_lifetime_even_when_active(self):
        token = self.store.create({"id": 1, "username": "ali", "role": "cashier"})
        for _ in range(7):
            self.clock[0] += 50
            self.store.get(token)
        self.assertIsNone(self.store.get(token))

    def test_revoke_user_ends_every_session_for_that_user_only(self):
        a1 = self.store.create({"id": 1, "username": "ali", "role": "cashier"})
        a2 = self.store.create({"id": 1, "username": "ali", "role": "cashier"})
        b = self.store.create({"id": 2, "username": "sara", "role": "admin"})
        self.store.revoke_user(1)
        self.assertIsNone(self.store.get(a1))
        self.assertIsNone(self.store.get(a2))
        self.assertIsNotNone(self.store.get(b))


class SessionUserCheckTests(FreshDatabase):
    def test_disabled_user_session_is_rejected_on_next_request(self):
        db.create_user("cashier1", "password123", "cashier")
        user = db.verify_login("cashier1", "password123")
        self.assertIsNotNone(db.session_user(user["id"]))
        db.set_user_active(user["id"], False)
        self.assertIsNone(db.session_user(user["id"]))


class LoginLockoutTests(FreshDatabase):
    def test_five_failures_lock_the_account_even_for_the_right_password(self):
        for _ in range(5):
            self.assertIsNone(db.verify_login("admin", "wrong-password"))
        with self.assertRaisesRegex(ValueError, "Too many failed"):
            db.verify_login("admin", "admin123")

    def test_lock_expires_and_success_resets_the_counter(self):
        clock = [0.0]
        with patch.object(db, "_lockout_clock", lambda: clock[0]):
            for _ in range(5):
                db.verify_login("admin", "nope")
            clock[0] += db.LOGIN_LOCK_SECONDS + 1
            self.assertIsNotNone(db.verify_login("admin", "admin123"))
            for _ in range(4):
                db.verify_login("admin", "nope")
            self.assertIsNotNone(db.verify_login("admin", "admin123"))

    def test_lock_survives_a_restart(self):
        for _ in range(5):
            db.verify_login("admin", "wrong-password")
        # A new process has none of this process's memory: it only sees the database.
        script = ("import sys; from pathlib import Path; from pos import database as db; db.DB_PATH = Path(sys.argv[1])\n"
                  "try:\n    db.verify_login('admin', 'admin123'); print('open')\n"
                  "except ValueError as exc:\n    print('locked' if 'Too many failed' in str(exc) else exc)")
        result = subprocess.run([sys.executable, "-c", script, str(db.DB_PATH)], cwd=ROOT,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.stdout.strip(), "locked", result.stderr)

    def test_admin_password_reset_lifts_the_lock(self):
        user_id = db.create_user("cashier1", "password123", "cashier")
        for _ in range(5):
            db.verify_login("Cashier1", "nope")
        with self.assertRaisesRegex(ValueError, "Too many failed"):
            db.verify_login("cashier1", "password123")
        if user_id is None:
            user_id = next(row["id"] for row in db.list_users() if row["username"] == "cashier1")
        db.reset_user_password(user_id, "temporary99")
        self.assertIsNotNone(db.verify_login("cashier1", "temporary99"))

    def test_supervisor_approval_is_also_rate_limited(self):
        db.create_user("cashier1", "password123", "cashier")
        pid = db.save_product(None, "lock-1", "Tea", "", 1, 5, 10, None, "admin")
        for _ in range(5):
            with self.assertRaises(ValueError):
                db.approve_price_override("cashier1", pid, 1, 4, "damaged", "admin", "guess",
                                          regular_price=5)
        with self.assertRaisesRegex(ValueError, "Too many failed"):
            db.approve_price_override("cashier1", pid, 1, 4, "damaged", "admin", "admin123",
                                      regular_price=5)


class PasswordChangeTests(FreshDatabase):
    def test_default_admin_must_change_password(self):
        self.assertTrue(db.verify_login("admin", "admin123")["must_change_password"])
        self.assertTrue(db.default_admin_pending())

    def test_change_own_password_clears_the_flag(self):
        db.change_own_password("admin", "admin123", "Better-pass-2026")
        user = db.verify_login("admin", "Better-pass-2026")
        self.assertFalse(user["must_change_password"])
        self.assertIsNone(db.verify_login("admin", "admin123"))
        self.assertFalse(db.default_admin_pending())

    def test_change_rejects_wrong_old_short_or_unchanged_password(self):
        with self.assertRaises(ValueError):
            db.change_own_password("admin", "wrong", "Better-pass-2026")
        with self.assertRaises(ValueError):
            db.change_own_password("admin", "admin123", "short")
        with self.assertRaises(ValueError):
            db.change_own_password("admin", "admin123", "admin123")

    def test_admin_reset_forces_user_to_choose_a_new_password(self):
        db.create_user("cashier1", "password123", "cashier")
        self.assertFalse(db.verify_login("cashier1", "password123")["must_change_password"])
        uid = db.verify_login("cashier1", "password123")["id"]
        db.reset_user_password(uid, "temporary123")
        self.assertTrue(db.verify_login("cashier1", "temporary123")["must_change_password"])

    def test_existing_database_still_using_admin123_gets_flagged(self):
        with db.connect() as conn:
            conn.execute("UPDATE users SET must_change_password=0 WHERE username='admin'")
        db.initialize()
        self.assertTrue(db.verify_login("admin", "admin123")["must_change_password"])


class MoneyRoundingTests(FreshDatabase):
    def test_line_total_rounds_half_up_to_the_cent(self):
        self.assertEqual(line_total(0.25, 0.06), 0.02)
        self.assertEqual(line_total(1, 0.145), 0.15)
        self.assertEqual(line_total(0.125, 4.2), 0.53)

    def test_percentage_discount_rounds_half_up(self):
        self.assertEqual(best_offer(1, 0.06, [{"kind": "percent", "value": 25, "name": "x"}])[0], 0.05)
        self.assertEqual(best_offer(1, 0.03, [{"kind": "percent", "value": 50, "name": "x"}])[0], 0.02)

    def test_partial_refund_prorates_half_up(self):
        pid = db.save_product(None, "round-1", "Parsley", "", 0.01, 0.05, 10, None, "admin", base_unit="kg")
        sale_id, total, _ = db.create_sale([{"product_id": pid, "qty": 0.5, "price": 0.05}], "Card", "admin")
        self.assertEqual(total, 0.03)
        item_id = db.sale_detail(sale_id)[1][0]["id"]
        self.assertEqual(db.quote_return(item_id, 0.25)["refund"], 0.02)


class PaymentMethodTests(FreshDatabase):
    def test_unknown_payment_method_is_rejected(self):
        pid = db.save_product(None, "pay-1", "Milk", "", 1, 10, 10, None, "admin")
        with self.assertRaisesRegex(ValueError, "payment method"):
            db.create_sale([{"product_id": pid, "qty": 1, "price": 10}], "Bitcoin??", "admin")
        self.assertEqual(db.get_product(pid)["stock"], 10)


@unittest.skipUnless(hasattr(__import__("time"), "tzset"), "Changing the time zone of a child process needs POSIX tzset")
class ReportDayBoundaryTests(unittest.TestCase):
    def test_financial_report_and_dashboard_use_the_same_local_day_as_z_report(self):
        script = textwrap.dedent("""
            import os, sys, tempfile, time
            os.environ["RETAIL_POS_DATA_DIR"] = tempfile.mkdtemp()
            time.tzset()
            sys.path.insert(0, sys.argv[1])
            from pos import database as db
            db.initialize()
            pid = db.save_product(None, "tz-1", "Bread", "", 1, 10, 10, None, "admin")
            db.create_sale([{"product_id": pid, "qty": 1, "price": 10}], "Card", "admin")
            day = db.get_z_report()["business_date"]
            print(db.get_z_report(day)["gross_sales"], db.financial_summary(day, day)["gross_sales"],
                  db.dashboard_data()[0], db.admin_dashboard_data()["today_sales"])
        """)
        for zone in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):
            env = {**os.environ, "TZ": zone}
            result = subprocess.run([sys.executable, "-I", "-c", script, str(ROOT)], env=env,
                                    capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout.split(), ["10.0"] * 4, msg=zone)


if __name__ == "__main__":
    unittest.main()
