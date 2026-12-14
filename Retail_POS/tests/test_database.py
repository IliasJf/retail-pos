import os
import tempfile
import unittest
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

TEMP = tempfile.TemporaryDirectory()
os.environ["RETAIL_POS_DATA_DIR"] = TEMP.name

from pos import database as db
from pos.receipts import format_receipt


class DatabaseWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.initialize()

    def test_day_close_backup_includes_committed_z_report_and_restores(self):
        with patch.object(db, "DB_PATH", Path(TEMP.name) / "day_backup.db"):
            db.initialize()
            pid = db.save_product(None, "backup-milk", "Backup Milk", "Food", 1, 3, 10, None, "admin")
            db.create_sale([{"product_id": pid, "qty": 2, "price": 3}], "Card", "admin")
            today = db.get_z_report()["business_date"]
            report = db.close_business_day(today, "admin")
            status = db.backup_status()
            self.assertEqual(status["latest"]["status"], "VERIFIED")
            successful = status["last_success"]
            self.assertTrue(successful["available"])
            self.assertEqual(successful["z_report_id"], report["id"])
            backup = Path(successful["path"])
            with sqlite3.connect(backup) as restored:
                self.assertEqual(restored.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(restored.execute("SELECT stock FROM products WHERE id=?", (pid,)).fetchone()[0], 8)
                self.assertEqual(restored.execute("SELECT total FROM sales").fetchone()[0], 600)  # stored as whole centimes
                self.assertEqual(restored.execute("SELECT business_date FROM z_reports").fetchone()[0], today)
            db.close_business_day(today, "admin")
            self.assertEqual(db.backup_status()["latest"]["id"], status["latest"]["id"])
            with patch.object(db, "DB_PATH", Path(TEMP.name) / "restore_target.db"):
                db.restore_database(backup)
                self.assertEqual(db.get_product(pid)["stock"], 8)
                self.assertEqual(db.get_z_report(today)["id"], report["id"])

    def test_backup_failure_keeps_day_closed_and_last_good_backup(self):
        with patch.object(db, "DB_PATH", Path(TEMP.name) / "backup_failure.db"):
            db.initialize()
            self.assertTrue(db.run_verified_backup("manual", "admin")["ok"])
            previous = db.backup_status()["last_success"]["path"]
            today = db.get_z_report()["business_date"]
            with patch.object(db, "backup_database", side_effect=OSError("Disk full")):
                report = db.close_business_day(today, "admin")
            self.assertIsNotNone(report["id"])
            status = db.backup_status()
            self.assertEqual(status["latest"]["status"], "FAILED")
            self.assertEqual(status["latest"]["error"], "Disk full")
            self.assertEqual(status["last_success"]["path"], previous)
            self.assertTrue(Path(previous).exists())
            self.assertTrue(db.run_verified_backup("manual", "admin")["ok"])
            self.assertEqual(db.backup_status()["latest"]["status"], "VERIFIED")

    def test_backup_verification_failure_preserves_destination_and_live_data(self):
        with patch.object(db, "DB_PATH", Path(TEMP.name) / "backup_atomic.db"):
            db.initialize()
            destination = Path(TEMP.name) / "good_backup.db"
            db.backup_database(destination)
            original = destination.read_bytes()
            with patch.object(db, "verify_backup", side_effect=ValueError("Restore verification failed")):
                with self.assertRaisesRegex(ValueError, "Restore verification failed"):
                    db.backup_database(destination)
            self.assertEqual(destination.read_bytes(), original)
            invalid = Path(TEMP.name) / "invalid_backup.db"
            invalid.write_bytes(b"not a database")
            with self.assertRaises(sqlite3.DatabaseError):
                db.restore_database(invalid)
            self.assertIsNotNone(db.verify_login("admin", "admin123"))
            self.assertEqual(list(Path(TEMP.name).glob(".restore_check_*.db")), [])

    def test_startup_backup_retries_failures_and_missing_files(self):
        with patch.object(db, "DB_PATH", Path(TEMP.name) / "startup_backup.db"):
            db.initialize()
            self.assertTrue(db.maybe_startup_backup("admin")["ok"])
            self.assertTrue(db.maybe_startup_backup("admin")["skipped"])
            with patch.object(db, "backup_database", side_effect=OSError("Storage unavailable")):
                self.assertFalse(db.run_verified_backup("manual", "admin")["ok"])
            retried = db.maybe_startup_backup("admin")
            self.assertTrue(retried["ok"])
            self.assertNotIn("skipped", retried)
            with patch.object(db.Path, "is_file", return_value=False):
                with patch.object(db, "run_verified_backup", return_value={"ok": True}) as run:
                    db.maybe_startup_backup("admin")
                    run.assert_called_once_with("startup", "admin")
            db.set_setting("auto_backup_enabled", "0")
            with patch.object(db, "run_verified_backup") as run:
                self.assertTrue(db.maybe_startup_backup("admin")["skipped"])
                run.assert_not_called()
    def test_held_sale_persists_reprices_and_completes_once(self):
        with patch.object(db, "DB_PATH", Path(TEMP.name) / "held_cart_test.db"):
            db.initialize()
            pid = db.save_product(None, "held-1", "Held Milk", "Dairy", 1, 3, 10, None, "admin")
            cart = [{"product_id": pid, "qty": 2, "price": 3, "override_price": 1,
                     "override_approval": "should-never-be-saved"}]
            saved = db.save_held_sale("held-test", cart, "cashier-a", note="Customer A")
            self.assertEqual(saved["revision"], 1)
            self.assertEqual(db.save_held_sale("held-test", cart, "cashier-a", note="Customer A"), saved)
            self.assertEqual(db.get_product(pid)["stock"], 10)
            self.assertEqual(len(db.list_held_sales("cashier-a")), 1)
            self.assertEqual(db.list_held_sales("cashier-b"), [])
            with self.assertRaisesRegex(ValueError, "unavailable"):
                db.resume_held_sale("held-test", "cashier-b")
            db.initialize()
            db.save_product(pid, "held-1", "Current Milk", "Dairy", 1, 4, 10, None, "admin")
            restored = db.resume_held_sale("held-test", "cashier-a")
            self.assertEqual(restored["note"], "Customer A")
            self.assertEqual(restored["cart"][0]["name"], "Current Milk")
            self.assertEqual(restored["cart"][0]["price"], 4)
            self.assertNotIn("override_price", restored["cart"][0])
            self.assertNotIn("override_approval", restored["cart"][0])
            self.assertEqual(db.quote_sale(restored["cart"], "cashier-a")["total"], 8)

            def complete(_):
                try:
                    db.create_sale(restored["cart"], "Card", "cashier-a", 8,
                                   held_sale_id="held-test", held_revision=1)
                    return "sold"
                except ValueError:
                    return "rejected"
            with ThreadPoolExecutor(max_workers=2) as workers:
                results = list(workers.map(complete, range(2)))
            self.assertEqual(sorted(results), ["rejected", "sold"])
            self.assertEqual(db.get_product(pid)["stock"], 8)
            self.assertEqual(db.list_held_sales("cashier-a"), [])

    def test_held_sale_revision_and_stock_conflicts_preserve_cart(self):
        with patch.object(db, "DB_PATH", Path(TEMP.name) / "held_cart_conflicts.db"):
            db.initialize()
            pid = db.save_product(None, "held-2", "Held Item", "Food", 1, 3, 5, None, "admin")
            cart = [{"product_id": pid, "qty": 4, "price": 3}]
            db.save_held_sale("held-conflict", cart, "cashier-a")
            db.save_held_sale("held-conflict", cart, "cashier-a", note="Updated", revision=1)
            with self.assertRaisesRegex(ValueError, "changed or completed"):
                db.create_sale(cart, "Card", "cashier-a", 12, held_sale_id="held-conflict", held_revision=1)
            with self.assertRaisesRegex(ValueError, "changed on another"):
                db.save_held_sale("held-conflict", cart, "cashier-a", note="Stale", revision=1)
            db.create_sale([{"product_id": pid, "qty": 2, "price": 3}], "Card", "cashier-b")
            restored = db.resume_held_sale("held-conflict", "cashier-a")
            self.assertEqual(restored["cart"][0]["stock"], 3)
            with self.assertRaisesRegex(ValueError, "Insufficient stock"):
                db.create_sale(restored["cart"], "Card", "cashier-a", 12,
                               held_sale_id="held-conflict", held_revision=2)
            self.assertEqual(len(db.list_held_sales("cashier-a")), 1)
            self.assertEqual(db.get_product(pid)["stock"], 3)

    def test_supervisor_refund_scope_stale_quote_and_audit(self):
        with patch.object(db, "DB_PATH", Path(TEMP.name) / "approved_refunds_test.db"):
            db.initialize()
            db.create_user("cashier-a", "cashier-a-password")
            db.create_user("cashier-b", "cashier-b-password")
            product = db.save_product(None, "refund-test", "Refund Item", "Food", 1, 3, 10, None, "admin")
            today = db.get_z_report()["business_date"]
            db.save_promotion(dict(product_id=product, name="Three for seven", starts_on=today,
                                   ends_on=today, kind="bundle", value=7, bundle_qty=3, coupon="",
                                   members_only=False), "admin")
            cart = [{"product_id": product, "qty": 3, "price": 3}]
            receipt, _, _ = db.create_sale(cart, "Cash", "cashier-a", 7, expected_lines=[7])
            _, items = db.sale_detail(receipt)
            line = items[0]["id"]
            quote = db.quote_return(line, 1, cashier_scope="cashier-a")
            self.assertEqual((quote["sale_id"], quote["refund"], quote["returned_quantity"]), (receipt, 2.33, 0))
            with self.assertRaisesRegex(ValueError, "not found"):
                db.quote_return(line, 1, cashier_scope="cashier-b")

            def record(operator="cashier-a", supervisor="admin", password="admin123", offer=quote):
                return db.process_approved_return(line, 1, True, operator, "Damaged package", "Cash",
                                                  supervisor, password, offer["refund"], offer["returned_quantity"])

            with self.assertRaisesRegex(ValueError, "administrator or supervisor"):
                record(supervisor="cashier-b", password="cashier-b-password")
            with self.assertRaisesRegex(ValueError, "not found"):
                record(operator="cashier-b")
            with self.assertRaisesRegex(ValueError, "Open a cash shift"):
                record()
            shift = db.open_cash_shift("cashier-a", 20)
            refund_id, amount = record()
            self.assertEqual(amount, 2.33)
            self.assertEqual(db.get_product(product)["stock"], 8)
            self.assertEqual(db.cash_shift_summary(shift)["cash_refunds"], 2.33)
            self.assertEqual(db.list_returns()[0]["approved_by"], "admin")
            with self.assertRaisesRegex(ValueError, "changed"):
                record()
            second = db.quote_return(line, 1, cashier_scope="cashier-a")
            self.assertEqual(record(offer=second)[1], 2.34)
            third = db.quote_return(line, 1, cashier_scope="cashier-a")
            self.assertEqual(record(offer=third)[1], 2.33)
            with self.assertRaisesRegex(ValueError, "remain eligible"):
                record(offer=third)
            self.assertEqual(db.get_product(product)["stock"], 10)
            db.close_cash_shift("cashier-a", 13)
            report = db.close_business_day(today, "admin")
            self.assertEqual(report["refunds"], 7)
            self.assertEqual(len(report["approved_refunds"]), 3)
            first = report["approved_refunds"][0]
            self.assertEqual(first["username"], "cashier-a")
            self.assertIn(f"Return #{refund_id}; sale #{receipt}; refund $2.33; Cash; approved by admin", first["details"])
            self.assertIn("Damaged package", first["details"])

    def test_supervisor_approval_matches_one_line_and_is_consumed_on_sale(self):
        with patch.object(db, "DB_PATH", Path(TEMP.name) / "price_approval_test.db"):
            db.initialize()
            db.create_user("operator", "operator-test-password")
            db.create_user("other-cashier", "another-test-password")
            product_id = db.save_product(None, "approval-test", "Approval Item", "Food", 1, 5, 20, None, "admin")
            with self.assertRaisesRegex(ValueError, "administrator or supervisor"):
                db.approve_price_override("operator", product_id, 2, 3, "Damaged label",
                                          "other-cashier", "another-test-password", regular_price=5)
            with self.assertRaisesRegex(ValueError, "administrator or supervisor"):
                db.approve_price_override("operator", product_id, 2, 3, "Damaged label", "admin", "wrong", regular_price=5)
            with self.assertRaisesRegex(ValueError, "regular price has changed"):
                db.approve_price_override("operator", product_id, 2, 3, "Damaged label",
                                          "admin", "admin123", regular_price=4)
            token = db.approve_price_override("operator", product_id, 2, 3, "Damaged label",
                                              "admin", "admin123", regular_price=5)
            line = {"product_id": product_id, "qty": 2, "price": 5,
                    "override_price": 3, "override_approval": token}
            self.assertEqual(db.quote_sale([line], "operator")["total"], 6)
            for bad_line, cashier in ((dict(line, qty=3), "operator"), (dict(line, override_price=2), "operator"),
                                      (line, "other-cashier")):
                with self.assertRaisesRegex(ValueError, "no longer matches"):
                    db.quote_sale([bad_line], cashier)
            with self.assertRaisesRegex(ValueError, "only one cart line"):
                db.quote_sale([line, line], "operator")
            with self.assertRaisesRegex(ValueError, "less than the sale total"):
                db.create_sale([line], "Cash", "operator", 1, expected_lines=[6])
            sale_id, total, _ = db.create_sale([line], "Cash", "operator", 6, expected_lines=[6])
            self.assertEqual(total, 6)
            self.assertEqual(db.get_product(product_id)["stock"], 18)
            with self.assertRaisesRegex(ValueError, "already used"):
                db.create_sale([line], "Cash", "operator", 6, expected_lines=[6])
            _, items = db.sale_detail(sale_id)
            self.assertEqual(items[0]["price_adjustment"], "Supervisor-approved price override")
            entry, = db.get_z_report()["approved_overrides"]
            self.assertEqual(entry["username"], "operator")
            self.assertIn(f"Sale #{sale_id}; approved by admin", entry["details"])
            self.assertIn("Damaged label", entry["details"])

            expired_token = db.approve_price_override("operator", product_id, 2, 3, "Damaged label",
                                                      "admin", "admin123", regular_price=5)
            with db.connect() as conn:
                conn.execute("UPDATE price_override_approvals SET expires_at=datetime('now','-1 second') WHERE sale_id IS NULL")
            with self.assertRaisesRegex(ValueError, "expired"):
                db.quote_sale([dict(line, override_approval=expired_token)], "operator")

    def test_receipt_filters_scope_and_original_totals_after_refund(self):
        with patch.object(db, "DB_PATH", Path(TEMP.name) / "receipts_test.db"):
            db.initialize()
            db.set_setting("store_name", "Original Market")
            product_id = db.save_product(None, "receipt-test", "Original product", "Food", 1, 5, 20,
                                         None, "admin", base_unit="bottle")
            today = db.get_z_report()["business_date"]
            db.save_promotion(dict(product_id=product_id, name="Two for eight", starts_on=today,
                                   ends_on=today, kind="bundle", value=8, bundle_qty=2, coupon="",
                                   members_only=False), "admin")
            cart = [{"product_id": product_id, "qty": 2, "price": 5}]
            sale_id, _, _ = db.create_sale(cart, "Cash", "cashier-a", 10, expected_lines=[8])
            other_id, _, _ = db.create_sale(cart, "Card", "cashier-b", 8, expected_lines=[8])
            _, items = db.sale_detail(sale_id)
            db.process_return(items[0]["id"], 1, False, "admin", refund_method="Card")
            db.set_setting("store_name", "Renamed Market")
            db.save_product(product_id, "receipt-test", "Renamed product", "Food", 1, 6, 16,
                            None, "admin", base_unit="piece")
            filtered = db.search_receipts(business_date=today, cashier="cashier-a", payment_method="Cash")
            self.assertEqual([row["id"] for row in filtered["rows"]], [sale_id])
            self.assertEqual(db.search_receipts(sale_id=other_id, cashier_scope="cashier-a")["rows"], [])
            self.assertEqual(db.sale_detail(other_id, cashier_scope="cashier-a"), (None, []))
            own = db.search_receipts(cashier="cashier-b", cashier_scope="cashier-a")
            self.assertEqual([row["id"] for row in own["rows"]], [sale_id])
            self.assertEqual([row["id"] for row in db.search_receipts(before_id=other_id)["rows"]], [sale_id])
            sale, items = db.sale_detail(sale_id, cashier_scope="cashier-a")
            self.assertEqual(items[0]["returned_qty"], 1)
            text = format_receipt(sale, items, "Receipt", "Thank you", duplicate=True)
            for expected in ("DUPLICATE", "Original Market", "Original product", "2 bottle = $8.00",
                             "Two for eight", "TOTAL: $8.00", "Received: $10.00", "Change: $2.00"):
                self.assertIn(expected, text)
            self.assertNotIn("Renamed", text)

    def test_z_report_reconciles_and_locks_the_closed_day(self):
        with patch.object(db, "DB_PATH", Path(TEMP.name) / "z_report_test.db"):
            db.initialize()
            product_id = db.save_product(None, "z-test", "Z Report Item", "Food", 1, 5, 20, None, "admin")
            cart = [{"product_id": product_id, "qty": 2, "price": 5}]
            today = db.get_z_report()["business_date"]
            self.assertIsNone(db.get_z_report(today)["id"])
            db.open_cash_shift("cashier-a", 20)
            db.open_cash_shift("cashier-b", 40)
            sale_id, _, _ = db.create_sale(cart, "Cash", "cashier-a", 10, require_shift=True)
            db.create_sale(cart, "Card", "cashier-b", 10, require_shift=True)
            db.cash_movement("cashier-a", "CASH_IN", 4)
            db.cash_movement("cashier-b", "CASH_OUT", 2)
            _, items = db.sale_detail(sale_id)
            db.process_return(items[0]["id"], 1, False, "cashier-a")
            preview = db.get_z_report(today)
            self.assertEqual(len(preview["open_shifts"]), 2)
            with self.assertRaisesRegex(ValueError, "Close every open cash shift"):
                db.close_business_day(today, "admin")
            db.close_cash_shift("cashier-a", 28)
            db.close_cash_shift("cashier-b", 38)

            report = db.close_business_day(today, "admin")
            self.assertIsNotNone(report["id"])
            self.assertEqual(report["closed_by"], "admin")
            self.assertEqual((report["sale_count"], report["refund_count"]), (2, 1))
            self.assertEqual((report["gross_sales"], report["refunds"], report["net_sales"]), (20, 5, 15))
            self.assertEqual((report["cash_in"], report["cash_out"]), (4, 2))
            self.assertEqual([(p["method"], p["sales"], p["refunds"]) for p in report["payments"]],
                             [("Card", 10, 0), ("Cash", 10, 5)])
            self.assertEqual([s["expected_cash"] for s in report["shifts"]], [29, 38])
            self.assertEqual([s["variance"] for s in report["shifts"]], [-1, 0])

            for attempt in (
                lambda: db.create_sale(cart, "Card", "cashier-a"),
                lambda: db.process_return(items[0]["id"], 1, False, "admin", refund_method="Card"),
                lambda: db.open_cash_shift("cashier-a", 20),
                lambda: db.cash_movement("cashier-a", "CASH_IN", 1),
                lambda: db.close_cash_shift("cashier-a", 20),
            ):
                with self.assertRaisesRegex(ValueError, "is closed"):
                    attempt()

            db.set_setting("store_name", "New Name")
            self.assertEqual(db.get_z_report(today), report)
            self.assertEqual(db.close_business_day(today, "another-admin"), report)

            tomorrow = (date.fromisoformat(today) + timedelta(days=1)).isoformat()
            with patch.object(db, "_business_clock", return_value=(f"{tomorrow} 12:00:00", tomorrow)):
                db.open_cash_shift("cashier-a", 20)
                db.create_sale(cart, "Card", "cashier-a", 10, require_shift=True)
                reopened = db.get_z_report(today)
                self.assertEqual(reopened, dict(report, is_current_day=False))

    def test_cash_checkout_uses_sum_of_rounded_line_totals(self):
        cart = []
        for barcode in ("rounding-1", "rounding-2"):
            product_id = db.save_product(None, barcode, barcode, "Bulk", 0.5, 1.19, 2, None, "admin")
            cart.append({"product_id": product_id, "name": barcode, "qty": 0.5, "price": 1.19})
        displayed_total = db.quote_sale(cart, "cashier1")["total"]
        # 0.5 kg x $1.19 = $0.595 per line, rounded half-up to $0.60 (float rounding used to give $0.59).
        self.assertEqual(displayed_total, 1.20)
        _, charged_total, change = db.create_sale(cart, "Cash", "cashier1", displayed_total)
        self.assertEqual(charged_total, displayed_total)
        self.assertEqual(change, 0)

    def test_promotions_date_coupon_membership_bundle_and_refunds(self):
        product_id = db.save_product(None, "promo-1", "Promo Beans", "Food", 0.50, 3, 10, None, "admin")
        customer_id = db.create_customer("Promotion Test Member", "555-0103")
        cart = [{"product_id": product_id, "qty": 3, "price": 3}]
        today = date.today()
        rule = dict(product_id=product_id, name="Bundle", starts_on=today.isoformat(),
                    ends_on=today.isoformat(), kind="bundle", bundle_qty=2, value=4,
                    coupon="", members_only=False)
        bundle = db.save_promotion(dict(rule, value=5), "admin")
        self.assertEqual(db.quote_sale(cart, "cashier1")["total"], 8)
        db.save_promotion(rule, "admin", bundle)
        self.assertEqual(db.quote_sale(cart, "cashier1")["total"], 7)
        yesterday = (today - timedelta(days=1)).isoformat()
        db.save_promotion(dict(rule, name="Expired", starts_on=yesterday, ends_on=yesterday,
                               kind="percent", value=100), "admin")
        tomorrow = (today + timedelta(days=1)).isoformat()
        db.save_promotion(dict(rule, name="Future", starts_on=tomorrow, ends_on=tomorrow,
                               kind="percent", value=100), "admin")
        member_offer = db.save_promotion(dict(rule, name="Member coupon", kind="percent", value=50,
                                             coupon="SAVE", members_only=True), "admin")
        self.assertEqual(db.quote_sale(cart, "cashier1")["total"], 7)
        with self.assertRaisesRegex(ValueError, "coupon does not apply"):
            db.quote_sale(cart, "cashier1", coupon="save")
        quote = db.quote_sale(cart, "cashier1", customer_id, " save ")
        self.assertEqual(quote["total"], 4.50)
        self.assertEqual(quote["lines"][0]["adjustment"], "Member coupon")
        db.deactivate_promotion(member_offer, "admin")
        with self.assertRaisesRegex(ValueError, "coupon does not apply"):
            db.create_sale(cart, "Card", "cashier1", 4.50, customer_id, "SAVE", [4.50])
        with self.assertRaisesRegex(ValueError, "pricing changed"):
            db.create_sale(cart, "Card", "cashier1", 4.50, expected_lines=[4.50])
        self.assertEqual(db.get_product(product_id)["stock"], 10)
        sale_id, total, _ = db.create_sale(cart, "Card", "cashier1", 7, expected_lines=[7])
        self.assertEqual(total, 7)
        _, items = db.sale_detail(sale_id)
        self.assertEqual(items[0]["price_adjustment"], "Bundle")
        refunds = [db.process_return(items[0]["id"], 1, False, "admin", refund_method="Card")[1]
                   for _ in range(3)]
        self.assertEqual(refunds, [2.33, 2.34, 2.33])

    def test_only_administrators_can_override_checkout_price(self):
        product_id = db.save_product(None, "promo-override", "Override Test", "Food", 0.50, 3, 10, None, "admin")
        cart = [{"product_id": product_id, "qty": 2, "price": 3, "override_price": 1.25}]
        with self.assertRaisesRegex(ValueError, "Only an administrator or supervisor"):
            db.quote_sale(cart, "cashier1")
        with self.assertRaisesRegex(ValueError, "Only an administrator or supervisor"):
            db.create_sale(cart, "Card", "cashier1", 2.50, expected_lines=[2.50])
        quote = db.quote_sale(cart, "admin")
        self.assertEqual(quote["total"], 2.50)
        sale_id, _, _ = db.create_sale(cart, "Card", "admin", 2.50, expected_lines=[2.50])
        _, items = db.sale_detail(sale_id)
        self.assertEqual(items[0]["price_adjustment"], "Admin price override")

    def test_default_admin_login_and_bad_password(self):
        self.assertEqual(db.verify_login("admin", "admin123")["role"], "admin")
        self.assertIsNone(db.verify_login("admin", "wrong"))

    def test_create_product_scan_and_sale_stock_deduction(self):
        product_id = db.save_product(None, "123456789012", "Test Soda", "Drinks", 0.5, 1.25, 8, None, "admin")
        product = db.find_product_by_barcode("123456789012")
        self.assertEqual(product["name"], "Test Soda")
        sale_id, total, change = db.create_sale([{"product_id": product_id, "barcode": product["barcode"], "name": product["name"], "qty": 2, "price": product["price"]}], "Cash", "cashier1", 5)
        self.assertGreater(sale_id, 0)
        self.assertAlmostEqual(total, 2.5)
        self.assertAlmostEqual(change, 2.5)
        after = db.get_product(product_id)
        self.assertAlmostEqual(after["stock"], 6)

    def test_insufficient_stock_rejects_sale(self):
        product_id = db.save_product(None, "987654321", "Test Chips", "Food", 0.2, 0.75, 1, None, "admin")
        with self.assertRaises(ValueError):
            db.create_sale([{"product_id": product_id, "barcode": "987654321", "name": "Test Chips", "qty": 2, "price": 0.75}], "Card", "cashier1", 0)


    def test_product_photo_is_normalized_and_stored(self):
        from PIL import Image
        from pos.images import save_product_image, absolute_image_path, remove_product_image
        photo_source = Path(TEMP.name) / "source_photo.png"
        Image.new("RGB", (80, 60), (40, 100, 160)).save(photo_source)
        saved_path = save_product_image(str(photo_source))
        absolute = absolute_image_path(saved_path)
        self.assertIsNotNone(absolute)
        self.assertTrue(absolute.exists())
        with Image.open(absolute) as image:
            self.assertEqual(image.format, "JPEG")
        remove_product_image(saved_path)
        self.assertIsNone(absolute_image_path(saved_path))

    def test_stock_adjustment_records_and_updates_stock(self):
        product_id = db.save_product(None, "555000111", "Test Juice", "Drinks", 0.4, 1.1, 3, None, "admin")
        db.adjust_stock(product_id, 4, "Delivery received", "admin")
        self.assertAlmostEqual(db.get_product(product_id)["stock"], 7)

    def test_cashier_user_creation_and_authentication(self):
        db.create_user("cashier1", "cashierpass123", "cashier")
        user = db.verify_login("cashier1", "cashierpass123")
        self.assertEqual(user["role"], "cashier")


    def test_customer_supplier_purchase_shift_return_and_profit_workflows(self):
        baseline = db.financial_summary()
        customer_id = db.create_customer("Jamie Customer", "555-0100", "jamie@example.test")
        supplier_id = db.create_supplier("Wholesale Foods", "Sam", "555-0199", "sales@example.test", "Main Street")
        product_id = db.save_product(None, "700000001", "Coffee", "Drinks", 2.0, 5.0, 2, None, "admin")
        purchase_id, purchase_total = db.receive_purchase(supplier_id, [{"product_id": product_id, "quantity": 10, "unit_cost": 2.5}], "admin")
        self.assertGreater(purchase_id, 0)
        self.assertAlmostEqual(purchase_total, 25.0)
        self.assertAlmostEqual(db.list_suppliers()[0]["balance"], 25.0)
        db.record_supplier_payment(supplier_id, 5.0, "Bank transfer", "admin")
        self.assertAlmostEqual(db.list_suppliers()[0]["balance"], 20.0)
        self.assertAlmostEqual(db.get_product(product_id)["stock"], 12)
        db.open_cash_shift("cashier_test", 20)
        sale_id, total, change = db.create_sale([{"product_id": product_id, "barcode": "700000001", "name": "Coffee", "qty": 2, "price": 5.0}], "Cash", "cashier_test", 12, customer_id=customer_id)
        self.assertAlmostEqual(total, 10.0)
        customer = db.list_customers("Jamie")[0]
        self.assertEqual(customer["points"], 10)
        sale, items = db.sale_detail(sale_id)
        self.assertEqual(len(items), 1)
        return_id, refund = db.process_return(items[0]["id"], 1, True, "admin", "Damaged package", "Cash")
        self.assertGreater(return_id, 0)
        self.assertAlmostEqual(refund, 5.0)
        self.assertAlmostEqual(db.get_product(product_id)["stock"], 11)
        db.cash_movement("cashier_test", "CASH_IN", 3, "float top-up")
        db.cash_movement("cashier_test", "CASH_OUT", 2, "petty cash")
        summary = db.cash_shift_summary(db.active_shift("cashier_test")["id"])
        # Opening 20 + cash sale 10 + cash in 3 - cash out 2 - cash refund 5.
        self.assertAlmostEqual(summary["expected_cash"], 26.0)
        close = db.close_cash_shift("cashier_test", 27)
        self.assertAlmostEqual(close["variance"], 1.0)
        db.add_expense("Utilities", "Electricity", 1.5, "admin")
        financial = db.financial_summary()
        self.assertAlmostEqual(financial["gross_sales"] - baseline["gross_sales"], 10.0)
        self.assertAlmostEqual(financial["refunds"] - baseline["refunds"], 5.0)
        self.assertAlmostEqual(financial["cost_of_goods"] - baseline["cost_of_goods"], 2.5)
        self.assertAlmostEqual(financial["gross_profit"] - baseline["gross_profit"], 2.5)
        self.assertAlmostEqual(financial["net_profit"] - baseline["net_profit"], 1.0)


    def test_backup_and_restore_integrity(self):
        import tempfile
        from pathlib import Path
        product_id = db.save_product(None, "restore-001", "Restore Check", "Test", 1, 2, 3, None, "admin")
        backup = Path(tempfile.mkdtemp()) / "restore_check.db"
        db.backup_database(backup)
        db.delete_product(product_id)
        self.assertEqual(db.get_product(product_id)["active"], 0)
        db.restore_database(backup)
        self.assertEqual(db.get_product(product_id)["active"], 1)


    def test_purchase_batches_expiry_alert_and_fefo_consumption(self):
        from datetime import datetime, timedelta
        supplier_id = db.create_supplier("Fresh Produce Supplier", "", "", "", "")
        product_id = db.save_product(None, "expiry-001", "Fresh Milk", "Dairy", 1.0, 2.0, 0, None, "admin")
        soon = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d")
        later = (datetime.now() + timedelta(days=12)).strftime("%Y-%m-%d")
        db.receive_purchase(supplier_id, [
            {"product_id": product_id, "quantity": 4, "unit_cost": 1.0, "batch_number": "MILK-A", "expiry_date": soon},
            {"product_id": product_id, "quantity": 6, "unit_cost": 1.1, "batch_number": "MILK-B", "expiry_date": later},
        ], "admin")
        batches = db.list_product_batches(30)
        milk_batches = [b for b in batches if b["product_id"] == product_id]
        self.assertEqual(len(milk_batches), 2)
        sale_id, total, change = db.create_sale([{"product_id": product_id, "name": "Fresh Milk", "qty": 5, "price": 2.0}], "Card", "expiry_cashier", 0)
        with db.connect() as conn:
            first = conn.execute("SELECT quantity_remaining FROM product_batches WHERE product_id=? AND batch_number='MILK-A'", (product_id,)).fetchone()
            second = conn.execute("SELECT quantity_remaining FROM product_batches WHERE product_id=? AND batch_number='MILK-B'", (product_id,)).fetchone()
        self.assertAlmostEqual(first[0], 0)
        self.assertAlmostEqual(second[0], 5)

    def test_expired_batch_is_not_sellable_and_can_be_written_off(self):
        from datetime import datetime, timedelta
        supplier_id = db.create_supplier("Expiry Test Supplier")
        product_id = db.save_product(None, "expiry-002", "Expired Yogurt", "Dairy", 0.5, 1.0, 0, None, "admin")
        expired = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")
        db.receive_purchase(supplier_id, [{"product_id": product_id, "quantity": 3, "unit_cost": 0.5, "batch_number": "YOG-OLD", "expiry_date": expired}], "admin")
        with self.assertRaisesRegex(ValueError, "unexpired"):
            db.create_sale([{"product_id": product_id, "name": "Expired Yogurt", "qty": 1, "price": 1.0}], "Card", "expiry_cashier", 0)
        batch = db.list_product_batches(30)[0]
        db.writeoff_batch(batch["id"], 3, "Expired product", "admin")
        self.assertAlmostEqual(db.get_product(product_id)["stock"], 0)

    def test_admin_dashboard_includes_management_kpis(self):
        product_id = db.save_product(None, "dash-001", "Dashboard Item", "Test", 2, 4, 7, None, "admin")
        data = db.admin_dashboard_data(5)
        for key in ("today_sales", "transactions", "products", "low_stock", "gross_profit_today", "stock_value", "expiring_batches", "supplier_balance", "recent", "low_rows", "expiring_rows", "top_products", "daily_sales"):
            self.assertIn(key, data)
        self.assertGreaterEqual(data["products"], 1)
        self.assertGreaterEqual(data["stock_value"], 14)


    def test_scale_barcode_weight_and_price_decoding(self):
        from pos.scale_barcodes import build_scale_barcode, decode_scale_barcode
        weight_code = build_scale_barcode("20", "00123", 125)
        decoded_weight = decode_scale_barcode(weight_code)
        self.assertEqual(decoded_weight["kind"], "weight")
        self.assertEqual(decoded_weight["plu"], "00123")
        self.assertAlmostEqual(decoded_weight["quantity"], 0.125)
        price_code = build_scale_barcode("21", "00123", 350)
        decoded_price = decode_scale_barcode(price_code)
        self.assertEqual(decoded_price["kind"], "price")
        self.assertEqual(decoded_price["plu"], "00123")
        self.assertAlmostEqual(decoded_price["amount"], 3.5)

    def test_scale_barcode_rejects_bad_check_digit(self):
        from pos.scale_barcodes import build_scale_barcode, decode_scale_barcode
        code = build_scale_barcode("20", "00124", 500)
        invalid = code[:-1] + str((int(code[-1]) + 1) % 10)
        with self.assertRaisesRegex(ValueError, "check digit"):
            decode_scale_barcode(invalid)

    def test_scale_plu_product_lookup_and_validation(self):
        product_id = db.save_product(None, "8901234500000", "Scale Apples", "Produce", 1.0, 2.5, 10, None, "admin", "00123")
        self.assertEqual(db.find_product_by_scale_code("00123")["id"], product_id)
        with self.assertRaisesRegex(ValueError, "five digits"):
            db.save_product(None, "8901234500001", "Bad PLU", "Produce", 1.0, 2.5, 1, None, "admin", "123")


    def test_scale_weight_barcode_sale_deducts_fractional_stock(self):
        from pos.scale_barcodes import build_scale_barcode, decode_scale_barcode
        product_id = db.save_product(None, "8901234500123", "Scale Bananas", "Produce", 1.0, 2.50, 2.0, None, "admin", "00321")
        label = build_scale_barcode("20", "00321", 125)
        decoded = decode_scale_barcode(label)
        sale_id, total, change = db.create_sale([{
            "product_id": product_id, "barcode": label, "name": "Scale Bananas",
            "qty": decoded["quantity"], "price": 2.50
        }], "Card", "scale_test_cashier", 0)
        self.assertGreater(sale_id, 0)
        self.assertEqual(total, 0.31)
        self.assertAlmostEqual(db.get_product(product_id)["stock"], 1.875)

    def test_scale_price_barcode_amount_is_used_as_expected_quantity(self):
        from pos.scale_barcodes import build_scale_barcode, decode_scale_barcode
        product_id = db.save_product(None, "8901234500124", "Scale Cheese", "Dairy", 2.0, 2.50, 5.0, None, "admin", "00322")
        decoded = decode_scale_barcode(build_scale_barcode("21", "00322", 350))
        quantity = decoded["amount"] / 2.50
        sale_id, total, _ = db.create_sale([{
            "product_id": product_id, "barcode": "scale-price-label", "name": "Scale Cheese",
            "qty": quantity, "price": 2.50
        }], "Card", "scale_price_cashier", 0)
        self.assertGreater(sale_id, 0)
        self.assertEqual(total, 3.50)
        self.assertAlmostEqual(db.get_product(product_id)["stock"], 3.6)


    def test_ean13_check_digit_matches_known_reference(self):
        from pos.scale_barcodes import is_valid_ean13
        self.assertTrue(is_valid_ean13("4006381333931"))


    def test_product_package_barcode_and_package_sales_convert_to_base_units(self):
        product_id = db.save_product(None, "990000000001", "Water Bottle", "Drinks", 0.3, 0.75, 48, None, "admin", base_unit="piece")
        unit_id = db.save_product_unit(product_id, "carton", 24, "990000000024", "admin")
        found = db.find_product_by_barcode("990000000024")
        self.assertEqual(found["id"], product_id)
        self.assertEqual(found["scan_unit_name"], "carton")
        self.assertAlmostEqual(found["scan_factor"], 24)
        sale_id, total, change = db.create_sale([{"product_id": product_id, "name": "Water Bottle", "qty": found["scan_factor"], "price": 0.75}], "Card", "package_cashier", 0)
        self.assertEqual(total, 18.0)
        self.assertAlmostEqual(db.get_product(product_id)["stock"], 24)

    def test_purchase_by_carton_updates_piece_stock_and_cost(self):
        supplier_id = db.create_supplier("Case Supplier")
        product_id = db.save_product(None, "990000000002", "Juice", "Drinks", 0.4, 1.0, 0, None, "admin", base_unit="piece")
        unit_id = db.save_product_unit(product_id, "carton", 24, "990000000025", "admin")
        purchase_id, total = db.receive_purchase(supplier_id, [{"product_id": product_id, "quantity": 2, "unit_cost": 12.0, "unit_id": unit_id}], "admin")
        self.assertGreater(purchase_id, 0)
        self.assertEqual(total, 24.0)
        product = db.get_product(product_id)
        self.assertAlmostEqual(product["stock"], 48)
        self.assertAlmostEqual(product["cost_price"], 0.5)

    def test_stocktake_counts_packages_aggregates_and_approval_adjusts_stock(self):
        product_id = db.save_product(None, "990000000003", "Canned Beans", "Food", 0.5, 1.0, 100, None, "admin", base_unit="piece")
        unit_id = db.save_product_unit(product_id, "carton", 12, "990000000026", "admin")
        session_id = db.create_stocktake("admin", "Aisle 1")
        db.record_stocktake_count(session_id, product_id, unit_id, 3, "admin")
        db.record_stocktake_count(session_id, product_id, None, 5, "admin")
        line = db.stocktake_lines(session_id)[0]
        self.assertAlmostEqual(line["book_qty"], 100)
        self.assertAlmostEqual(line["counted_qty"], 41)
        self.assertAlmostEqual(line["variance"], -59)
        result = db.approve_stocktake(session_id, "admin")
        self.assertEqual(result["products_counted"], 1)
        self.assertEqual(result["adjusted_products"], 1)
        self.assertAlmostEqual(db.get_product(product_id)["stock"], 41)
        self.assertEqual(db.list_stocktakes()[0]["status"], "APPROVED")

    def test_stocktake_blocks_approval_when_stock_changes_and_allows_recount(self):
        product_id = db.save_product(None, "990000000004", "Rice Bag", "Food", 1.0, 2.0, 10, None, "admin")
        session_id = db.create_stocktake("admin")
        db.record_stocktake_count(session_id, product_id, None, 9, "admin")
        db.adjust_stock(product_id, 1, "Delivery during count", "admin")
        with self.assertRaisesRegex(ValueError, "Stock changed after counting"):
            db.approve_stocktake(session_id, "admin")
        db.record_stocktake_count(session_id, product_id, None, 10, "admin", replace=True)
        result = db.approve_stocktake(session_id, "admin")
        self.assertEqual(result["products_counted"], 1)
        self.assertAlmostEqual(db.get_product(product_id)["stock"], 10)

    def test_stocktake_cancel_does_not_change_stock(self):
        product_id = db.save_product(None, "990000000005", "Pasta", "Food", 0.2, 0.5, 5, None, "admin")
        session_id = db.create_stocktake("admin")
        db.record_stocktake_count(session_id, product_id, None, 3, "admin")
        db.cancel_stocktake(session_id, "admin")
        self.assertAlmostEqual(db.get_product(product_id)["stock"], 5)
        with self.assertRaisesRegex(ValueError, "draft stocktake"):
            db.record_stocktake_count(session_id, product_id, None, 4, "admin")


    def test_base_unit_cannot_change_while_package_conversions_exist(self):
        product_id = db.save_product(None, "990000000006", "Milk Bottle", "Dairy", 0.4, 1.0, 24, None, "admin", base_unit="piece")
        db.save_product_unit(product_id, "carton", 12, "990000000027", "admin")
        with self.assertRaisesRegex(ValueError, "package conversions"):
            db.save_product(product_id, "990000000006", "Milk Bottle", "Dairy", 0.4, 1.0, 24, None, "admin", base_unit="kg")

    def test_product_barcode_cannot_collide_with_existing_package_barcode(self):
        first = db.save_product(None, "990000000007", "Soda Bottle", "Drinks", 0.2, 0.5, 24, None, "admin")
        db.save_product_unit(first, "carton", 24, "990000000028", "admin")
        with self.assertRaisesRegex(ValueError, "package unit"):
            db.save_product(None, "990000000028", "Second Product", "Drinks", 0.2, 0.5, 5, None, "admin")


if __name__ == "__main__":
    unittest.main()
