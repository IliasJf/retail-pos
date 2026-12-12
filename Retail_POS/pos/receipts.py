"""Format original and duplicate customer receipts, and money in the store's currency."""
from .pricing import tax_summary

_currency = {"symbol": "$", "after": False}


def configure_currency(symbol="$", after=False):
    """Set how amounts are shown, e.g. ("$", False) -> $12.50 or ("DH", True) -> 12.50 DH."""
    _currency["symbol"] = (symbol or "").strip() or "$"
    _currency["after"] = bool(after)


def currency_symbol():
    return _currency["symbol"]


def money(value):
    amount = f"{float(value):,.2f}"
    return f"{amount} {_currency['symbol']}" if _currency["after"] else f"{_currency['symbol']}{amount}"


def _field(row, key, default=""):
    try:
        value = row[key]
    except (KeyError, IndexError):
        return default
    return default if value is None else value


def format_receipt(sale, items, title, thanks, *, duplicate=False, width=36, tax_label="TVA"):
    width = max(28, int(width))
    store = _field(sale, "receipt_store") or "Retail POS"
    lines = [store.center(width)]
    for extra in (_field(sale, "receipt_address"), _field(sale, "receipt_tax_id")):
        if extra:
            lines.append(str(extra)[:width].center(width))
    lines.append(title.center(width))
    if duplicate:
        lines.append("DUPLICATE".center(width))
    timestamp = sale["created_at"]
    if duplicate:
        # Stored times are UTC; show the store's local time when the database provides it.
        timestamp = _field(sale, "local_time") or f"{timestamp} UTC"
    lines.extend(["=" * width, f"Sale: #{sale['id']}", timestamp,
                  f"Cashier: {sale['cashier']}", f"Payment: {sale['payment_method']}", "-" * width])
    for item in items:
        lines.append(item["product_name"][:width - 4])
        quantity = f"{item['quantity']:.3f}" if item["receipt_unit"] == "kg" else f"{item['quantity']:g}"
        description = " ".join(part for part in (quantity, item["receipt_unit"]) if part)
        if item["price_adjustment"]:
            lines.append(f" {description} = {money(item['line_total'])}")
            lines.append(f" {item['price_adjustment']}")
        else:
            lines.append(f" {description} x {money(item['unit_price'])} = {money(item['line_total'])}")
    lines.extend(["-" * width, f"TOTAL: {money(sale['total'])}"])
    taxes = tax_summary([{"tax_rate": _field(i, "tax_rate", 0), "tax_amount": _field(i, "tax_amount", 0),
                          "line_total": i["line_total"]} for i in items])
    if taxes:
        column = (width - 12) // 2
        lines.append(f"{'':<12}{'HT':>{column}}{tax_label:>{column}}")
        for group in taxes:
            label = f"{tax_label} {group['rate']:g}%"
            lines.append(f"{label:<12}{group['net']:>{column}.2f}{group['tax']:>{column}.2f}")
    points = int(_field(sale, "points_redeemed", 0) or 0)
    if points:
        paid = float(_field(sale, "points_value", 0) or 0)
        lines.extend([f"Loyalty points: {points} pts = {money(paid)}",
                      f"Paid ({sale['payment_method']}): {money(float(sale['total']) - paid)}"])
    if sale["payment_method"] == "Cash":
        lines.extend([f"Received: {money(sale['amount_tendered'])}", f"Change: {money(sale['change_due'])}"])
    lines.extend(["=" * width, thanks.center(width), ""])
    return "\n".join(lines)


def currency_after():
    return _currency["after"]
