"""What the customer display shows, worked out from the ticket (no Qt needed)."""
import unittest

from pos.customer_display import display_state, first_name


def item(name, qty, price, unit="piece"):
    return {"name": name, "qty": qty, "price": price, "unit": unit}


class DisplayStateTests(unittest.TestCase):
    def test_empty_ticket_is_idle_with_the_store_name(self):
        state = display_state("Hanout Salam", [], [], 0)
        self.assertEqual((state["mode"], state["store"]), ("idle", "Hanout Salam"))

    def test_ticket_shows_the_last_item_and_the_amount_due(self):
        cart = [item("Atay Sultan 200g", 1, 14.5), item("Sidi Ali 1.5L", 3, 6.0)]
        state = display_state("S", cart, [14.5, 18.0], 32.5)
        self.assertEqual(state["mode"], "ticket")
        self.assertEqual(state["last"], {"name": "Sidi Ali 1.5L", "qty": 3, "unit": "piece", "price": 6.0, "total": 18.0})
        self.assertEqual((state["count"], state["due"]), (2, 32.5))

    def test_only_the_newest_eight_lines_are_listed_newest_last(self):
        cart = [item(f"P{i}", 1, 1.0) for i in range(12)]
        state = display_state("S", cart, [1.0] * 12, 12.0)
        self.assertEqual([line["name"] for line in state["lines"]], [f"P{i}" for i in range(4, 12)])
        self.assertEqual(state["count"], 12)

    def test_weighed_item_keeps_its_unit(self):
        state = display_state("S", [item("Tomates (kg)", 1.235, 7.95, "kg")], [9.82], 9.82)
        self.assertEqual((state["last"]["qty"], state["last"]["unit"]), (1.235, "kg"))

    def test_payment_shows_cash_and_change(self):
        state = display_state("S", [item("A", 1, 38.22)], [38.22], 38.22, paying=True, method="Cash", cash=100)
        self.assertEqual(state["mode"], "payment")
        self.assertEqual((state["cash"], state["change"]), (100, 61.78))

    def test_not_enough_cash_yet_shows_no_change(self):
        state = display_state("S", [item("A", 1, 38.22)], [38.22], 38.22, paying=True, method="Cash", cash=20)
        self.assertIsNone(state["change"])

    def test_card_payment_shows_no_cash(self):
        state = display_state("S", [item("A", 1, 10)], [10], 10, paying=True, method="Card", cash=50)
        self.assertEqual((state["method"], state["cash"], state["change"]), ("Card", None, None))

    def test_customer_shows_first_name_and_points_only(self):
        state = display_state("S", [item("A", 1, 10)], [10], 10, customer_name="Fatima Zahra", points=1250, points_paid=20.0)
        self.assertEqual((state["customer"], state["points"], state["points_paid"]), ("Fatima", 1250, 20.0))
        self.assertNotIn("0612345678", repr(state))

    def test_first_name(self):
        self.assertEqual(first_name("  Fatima   Zahra "), "Fatima")
        self.assertEqual(first_name(""), "")


if __name__ == "__main__":
    unittest.main()
