"""Customer display: what the customer sees on a second screen facing them.

display_state() turns the ticket into plain data; the window in screens/customer_display_window.py draws it.
Only the customer's first name and points are shown, never their phone number.
"""

MAX_LINES = 8


def first_name(name):
    parts = str(name or "").split()
    return parts[0] if parts else ""


def display_state(store, cart, line_totals, due, *, paying=False, method="Cash", cash=0.0,
                  customer_name="", points=None, points_paid=0.0):
    """Everything the customer display needs, from the ticket in progress.

    cart: the register's items (name, qty, price, unit); line_totals: each line's total after offers.
    """
    lines = []
    for entry, total in zip(cart, line_totals):
        lines.append({"name": entry["name"], "qty": entry["qty"], "unit": entry.get("unit") or "piece",
                      "price": entry["price"], "total": total})
    state = {"store": store, "mode": "idle", "lines": lines[-MAX_LINES:], "last": lines[-1] if lines else None,
             "count": len(lines), "due": round(float(due or 0), 2), "method": method, "cash": None, "change": None,
             "customer": first_name(customer_name), "points": points, "points_paid": round(float(points_paid or 0), 2)}
    if not lines:
        return state
    state["mode"] = "payment" if paying else "ticket"
    if paying and method == "Cash":
        state["cash"] = cash
        if cash and cash >= state["due"]:
            state["change"] = round(cash - state["due"], 2)
    return state
