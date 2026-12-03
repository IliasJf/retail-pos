"""Small, Qt-free helpers for the cash register: typed entries, quick cash and drawer commands."""
from math import isfinite

MAX_SCAN_QUANTITY = 9999
MAX_QUICK_CASH_BUTTONS = 6


def _number(text):
    value = float(text.strip().replace(",", "."))
    if not isfinite(value):
        raise ValueError
    return value


def parse_scan_entry(text):
    """'12*5449000000996' -> (12.0, '5449000000996'); a plain code -> (None, code)."""
    text = (text or "").strip()
    if "*" not in text:
        return None, text
    quantity_text, code = text.split("*", 1)
    code = code.strip()
    try:
        quantity = _number(quantity_text)
    except ValueError:
        quantity = 0
    if not code or not 0 < quantity <= MAX_SCAN_QUANTITY:
        raise ValueError(f"Type a quantity from 1 to {MAX_SCAN_QUANTITY}, then * and the barcode (example: 12*5449000000996).")
    return quantity, code


def parse_quick_cash(text):
    """'100,20,50' -> [20.0, 50.0, 100.0] for the quick cash buttons."""
    amounts = set()
    for part in (text or "").split(","):
        if not part.strip():
            continue
        try:
            value = _number(part)
        except ValueError:
            raise ValueError("Quick cash amounts must be numbers, for example 20,50,100.") from None
        if value <= 0:
            raise ValueError("Quick cash amounts must be greater than zero.")
        amounts.add(round(value, 2))
    if len(amounts) > MAX_QUICK_CASH_BUTTONS:
        raise ValueError(f"Use at most {MAX_QUICK_CASH_BUTTONS} quick cash amounts.")
    return sorted(amounts)


def cash_drawer_pulse(pin=0):
    """ESC/POS 'generate pulse' command that opens a drawer connected to the receipt printer."""
    return bytes([0x1B, 0x70, 1 if pin else 0, 25, 250])
