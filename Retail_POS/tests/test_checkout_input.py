import unittest

from pos.checkout_input import parse_quick_cash, parse_scan_entry, cash_drawer_pulse


class ScanEntryTests(unittest.TestCase):
    def test_plain_code_has_no_quantity(self):
        self.assertEqual(parse_scan_entry(" 5449000000996 "), (None, "5449000000996"))

    def test_quantity_prefix(self):
        self.assertEqual(parse_scan_entry("12*5449000000996"), (12.0, "5449000000996"))
        self.assertEqual(parse_scan_entry("1,5 * milk"), (1.5, "milk"))

    def test_invalid_quantity_prefix(self):
        for text in ("0*123", "-2*123", "abc*123", "*123", "12*", "100000*123"):
            with self.assertRaises(ValueError, msg=text):
                parse_scan_entry(text)


class QuickCashTests(unittest.TestCase):
    def test_parses_sorted_unique_amounts(self):
        self.assertEqual(parse_quick_cash("100, 20,50,20"), [20.0, 50.0, 100.0])
        self.assertEqual(parse_quick_cash(""), [])

    def test_rejects_bad_amounts(self):
        for text in ("20,abc", "0", "-5", "1,2,3,4,5,6,7"):
            with self.assertRaises(ValueError, msg=text):
                parse_quick_cash(text)


class DrawerPulseTests(unittest.TestCase):
    def test_escpos_drawer_kick_bytes(self):
        self.assertEqual(cash_drawer_pulse(), b"\x1bp\x00\x19\xfa")
        self.assertEqual(cash_drawer_pulse(pin=1), b"\x1bp\x01\x19\xfa")


if __name__ == "__main__":
    unittest.main()
