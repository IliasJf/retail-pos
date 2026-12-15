"""Locking the till: who may unlock it, and unlock attempts counting toward the sign-in lockout."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("RETAIL_POS_DATA_DIR", tempfile.mkdtemp(prefix="retailpos_tests_"))
from pos import database as db  # noqa: E402
from pos import network  # noqa: E402


class TillLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, "DB_PATH", Path(self.tmp.name) / "pos.db")
        self.patch.start()
        db.initialize()
        db.reset_login_failures()
        for name, role in (("cashier1", "cashier"), ("cashier2", "cashier"), ("super1", "supervisor")):
            db.create_user(name, "password123", role)

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_lock_is_logged(self):
        db.log_till_lock("cashier1")
        self.assertEqual(db.activity_log(1)[0]["action"], "TILL_LOCK")

    def test_same_cashier_unlocks(self):
        self.assertEqual(db.unlock_till("cashier1", "cashier1", "password123"), "cashier1")
        self.assertEqual(db.activity_log(1)[0]["action"], "TILL_UNLOCK")

    def test_supervisor_unlocks_and_is_logged(self):
        self.assertEqual(db.unlock_till("cashier1", "super1", "password123"), "super1")
        entry = db.activity_log(1)[0]
        self.assertEqual((entry["username"], entry["action"], entry["details"]), ("cashier1", "TILL_UNLOCK", "by super1"))

    def test_other_cashier_cannot_unlock(self):
        with self.assertRaisesRegex(ValueError, "Only cashier1 or a supervisor or administrator can unlock this till."):
            db.unlock_till("cashier1", "cashier2", "password123")

    def test_wrong_password(self):
        with self.assertRaisesRegex(ValueError, "Wrong password."):
            db.unlock_till("cashier1", "cashier1", "nope")

    def test_wrong_passwords_lock_the_account(self):
        for _ in range(db.LOGIN_MAX_FAILURES):
            with self.assertRaises(ValueError):
                db.unlock_till("cashier1", "cashier1", "nope")
        with self.assertRaisesRegex(ValueError, "Too many failed sign-in attempts"):
            db.unlock_till("cashier1", "cashier1", "password123")

    def test_network_check_does_not_change_token(self):
        user = {"id": 3, "username": "super1", "role": "supervisor", "must_change_password": False}
        with patch.object(network, "enabled", return_value=True), \
             patch.object(network, "request", return_value=user) as request, \
             patch.object(network, "set_token") as set_token:
            self.assertEqual(db.check_password("super1", "password123"), user)
        set_token.assert_not_called()
        self.assertEqual(request.call_args[0][:2], ("POST", "/auth/check"))


class ServerUnreachableTests(unittest.TestCase):
    """The lock screen offers Log out only when the server cannot be reached, not when it refuses."""

    def test_no_connection_raises_server_unreachable(self):
        import requests
        with patch.object(network, "get_server_url", return_value="http://pos.test:8000"), \
             patch.object(requests, "request", side_effect=requests.ConnectionError("refused")):
            with self.assertRaises(network.ServerUnreachable):
                network.request("POST", "/till/unlock", json_data={})

    def test_server_refusal_is_not_unreachable(self):
        import requests
        response = requests.Response()
        response.status_code = 400
        response._content = b'{"detail": "Wrong password."}'
        with patch.object(network, "get_server_url", return_value="http://pos.test:8000"), \
             patch.object(requests, "request", return_value=response):
            with self.assertRaises(RuntimeError) as raised:
                network.request("POST", "/till/unlock", json_data={})
        self.assertNotIsInstance(raised.exception, network.ServerUnreachable)
        self.assertEqual(str(raised.exception), "Wrong password.")


class TillLockServerTests(unittest.TestCase):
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
        from server import api
        self.api = api

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_unlock_route_uses_the_signed_in_till_user(self):
        from fastapi import HTTPException
        till = {"username": "cashier1", "role": "cashier"}
        self.assertEqual(self.api.till_unlock(self.api.UnlockBody(username="super1", password="password123"), till),
                         {"unlocked_by": "super1"})
        with self.assertRaises(HTTPException) as refused:
            self.api.till_unlock(self.api.UnlockBody(username="cashier1", password="wrong"), till)
        self.assertEqual(refused.exception.status_code, 400)

    def test_check_route_issues_no_session(self):
        before = len(self.api.SESSIONS._sessions) if hasattr(self.api.SESSIONS, "_sessions") else None
        user = self.api.auth_check(self.api.LoginBody(username="super1", password="password123"), {"username": "cashier1"})
        self.assertEqual(user["username"], "super1")
        if before is not None:
            self.assertEqual(len(self.api.SESSIONS._sessions), before)


if __name__ == "__main__":
    unittest.main()
