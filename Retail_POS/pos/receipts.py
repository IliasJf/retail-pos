"""Format original and duplicate customer receipts."""


def money(value):
    return f"${float(value):,.2f}"


def format_receipt(sale, items, title, thanks, *, duplicate=False):
    store = sale["receipt_store"] or "Retail POS"
    lines = [store.center(36), title.center(36)]
    if duplicate:
        lines.append("DUPLICATE".center(36))
    timestamp = sale["created_at"]
    if duplicate:
        timestamp += " UTC"
    lines.extend(["=" * 36, f"Sale: #{sale['id']}", timestamp,
                  f"Cashier: {sale['cashier']}", f"Payment: {sale['payment_method']}", "-" * 36])
    for item in items:
        lines.append(item["product_name"][:32])
        quantity = f"{item['quantity']:.3f}" if item["receipt_unit"] == "kg" else f"{item['quantity']:g}"
        description = " ".join(part for part in (quantity, item["receipt_unit"]) if part)
        if item["price_adjustment"]:
            lines.append(f" {description} = {money(item['line_total'])}")
            lines.append(f" {item['price_adjustment']}")
        else:
            lines.append(f" {description} x {money(item['unit_price'])} = {money(item['line_total'])}")
    lines.extend(["-" * 36, f"TOTAL: {money(sale['total'])}"])
    if sale["payment_method"] == "Cash":
        lines.extend([f"Received: {money(sale['amount_tendered'])}", f"Change: {money(sale['change_due'])}"])
    lines.extend(["=" * 36, thanks.center(36), ""])
    return "\n".join(lines)
