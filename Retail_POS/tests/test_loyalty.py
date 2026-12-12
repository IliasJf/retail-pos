"""Spending loyalty points at checkout."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("RETAIL_POS_DATA_DIR", tempfile.mkdtemp())

from pos import database as db
from pos.receipts import format_receipt


class LoyaltyDatabase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(db, "DB_PATH", Path(self.tmp.name) / "pos.db")
        self.db_patch.start()
        db.reset_login_failures()
        db.initialize()
        db.set_setting("loyalty_point_value", "0.10")  # 1 point = 0.10
        self.pid = db.save_product(None, "loy-1", "Olive oil", "", 20, 50, 100, None, "admin", tax_rate=20)
        self.cid = db.create_customer("Fatima", "0600000000")
        db.open_cash_shift("admin", 100)
        with db.connect() as conn:
            conn.execute("UPDATE customers SET points=300 WHERE id=?", (self.cid,))

    def tearDown(self):
        self.db_patch.stop()
        self.tmp.cleanup()

    def points(self):
        return next(c for c in db.list_customers() if c["id"] == self.cid)["points"]

    def sell(self, qty, method, tendered=0, points=0):
        cart = [{"product_id": self.pid, "qty": qty, "price": 50}]
        return db.create_sale(cart, method, "admin", tendered, customer_id=self.cid, points_redeemed=points)


class RedeemTests(LoyaltyDatabase):
    def test_points_pay_part_of_a_cash_sale(self):
        sale_id, total, change = self.sell(2, "Cash", tendered=80, points=250)  # 100 due, 25 paid in points
        self.assertEqual(total, 100)
        self.assertEqual(change, 5)  # 80 cash for 75 due
        sale = db.sale_detail(sale_id)[0]
        self.assertEqual((sale["points_redeemed"], sale["points_value"]), (250, 25))
        self.assertEqual(self.points(), 300 - 250 + 75)  # earns only on the 75 paid in money
        sale, items = db.sale_detail(sale_id)
        text = format_receipt(sale, items, "RECEIPT", "Thanks", duplicate=True)
        self.assertIn("Loyalty points: 250 pts = $25.00", text)
        self.assertIn("Paid (Cash): $75.00", text)
        self.assertIn("Change: $5.00", text)

    def test_cash_drawer_and_z_report_count_points_separately(self):
        self.sell(2, "Cash", tendered=75, points=250)
        shift = db.active_shift("admin")
        self.assertEqual(db.cash_shift_summary(shift["id"])["expected_cash"], 175)  # 100 float + 75 cash
        report = db.get_z_report()
        payments = {row["method"]: row["sales"] for row in report["payments"]}
        self.assertEqual(payments, {"Cash": 75, "Loyalty points": 25})
        self.assertEqual(report["gross_sales"], 100)

    def test_cannot_spend_more_points_than_the_customer_has_or_the_sale_is_worth(self):
        with self.assertRaisesRegex(ValueError, "only has 300 points"):
            self.sell(2, "Card", points=400)
        with db.connect() as conn:
            conn.execute("UPDATE customers SET points=1000 WHERE id=?", (self.cid,))
        with self.assertRaisesRegex(ValueError, "worth more than"):
            self.sell(1, "Card", points=600)  # 600 points = 60, the sale is only 50
        self.assertEqual(self.points(), 1000)

    def test_points_need_a_registered_customer(self):
        with self.assertRaisesRegex(ValueError, "registered customer"):
            db.create_sale([{"product_id": self.pid, "qty": 1, "price": 50}], "Card", "admin", points_redeemed=10)

    def test_redeem_quote_tells_the_register_how_many_points_can_be_used(self):
        quote = db.loyalty_quote(self.cid, 20)
        self.assertEqual(quote, {"points": 300, "point_value": 0.10, "max_points": 200, "max_value": 20})


class RefundTests(LoyaltyDatabase):
    def test_refund_gives_back_points_for_the_part_paid_in_points(self):
        sale_id, _, _ = self.sell(2, "Card", points=250)  # 100: 25 points value + 75 card
        balance_after_sale = self.points()
        item_id = db.sale_detail(sale_id)[1][0]["id"]
        quote = db.quote_return(item_id, 1)
        self.assertEqual((quote["refund"], quote["points_back"]), (37.5, 125))
        return_id, refund = db.process_return(item_id, 1, True, "admin", "leaking", "Card")
        self.assertEqual(refund, 37.5)
        self.assertEqual(self.points(), balance_after_sale + 125 - 37)
        report = db.get_z_report()
        self.assertEqual(report["refunds"], 50)  # 37.50 card + 12.50 in points
        refunds = {row["method"]: row["refunds"] for row in report["payments"]}
        self.assertEqual(refunds, {"Card": 37.5, "Loyalty points": 12.5})
        self.assertEqual(db.financial_summary(report["business_date"], report["business_date"])["refunds"], 50)
        db.process_return(item_id, 1, True, "admin", "leaking", "Card")
        self.assertEqual(db.get_z_report()["refunds"], 100)


if __name__ == "__main__":
    unittest.main()
