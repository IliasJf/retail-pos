"""Render README screenshots of the real app into ../docs/screenshots (uses a temporary demo database).

Run on Windows with:  .venv\\Scripts\\python tests\\make_screenshots.py
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["RETAIL_POS_DATA_DIR"] = tempfile.mkdtemp(prefix="retailpos_shots_")
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from pos import database as db
from pos.theme import STYLESHEET

app = QApplication(sys.argv)
app.setStyleSheet(STYLESHEET)

db.initialize()
for key, value in {"store_name": "Hanout Salam", "currency": "MAD", "currency_symbol": "DH",
                   "currency_symbol_after": "1", "store_address": "12 Rue Atlas, Casablanca",
                   "tax_id": "ICE 001234567000089", "quick_cash": "20,50,100,200", "default_tax_rate": "20"}.items():
    db.set_setting(key, value)
products = [("6111000000001", "Sidi Ali 1.5L", "Drinks", 3, 6.00, 120, 20),
            ("6111000000002", "Khobz", "Bakery", 0.5, 1.20, 200, 0),
            ("6111000000003", "Atay Sultan 200g", "Grocery", 9, 14.50, 40, 20),
            ("6111000000004", "Lait Centrale 1L", "Dairy", 5, 7.50, 60, 7),
            ("6111000000005", "Huile Lesieur 1L", "Grocery", 14, 19.90, 4, 10),
            ("6111000000006", "Sucre Cosumar 1kg", "Grocery", 8, 10.50, 35, 7),
            ("6111000000007", "Couscous Dari 1kg", "Grocery", 9, 13.00, 3, 0),
            ("6111000000008", "Fromage Kiri x8", "Dairy", 11, 15.90, 25, 20)]
ids = {}
for barcode, name, category, cost, price, stock, rate in products:
    ids[barcode] = db.save_product(None, barcode, name, category, cost, price, stock, None, "admin", tax_rate=rate)
db.open_cash_shift("admin", 200)
for cart, method in (([("6111000000001", 6), ("6111000000004", 2)], "Cash"),
                     ([("6111000000003", 1), ("6111000000008", 2), ("6111000000002", 4)], "Card"),
                     ([("6111000000005", 1), ("6111000000006", 2)], "Cash")):
    lines = [{"product_id": ids[b], "qty": q, "price": next(p[4] for p in products if p[0] == b)} for b, q in cart]
    quote = db.quote_sale(lines, "admin")
    db.create_sale(lines, method, "admin", 200 if method == "Cash" else 0,
                   expected_lines=[line["line_total"] for line in quote["lines"]])

# A cashier and a supervisor with their own shifts and sales, and a loyalty customer.
db.create_user("sara", "password123", "cashier")
db.create_user("youssef", "password123", "supervisor")
db.set_setting("loyalty_point_value", "0.10")
customer = db.create_customer("Fatima Zahra", "0612345678")
with db.connect() as conn:
    conn.execute("UPDATE customers SET points=1250 WHERE id=?", (customer,))
db.open_cash_shift("sara", 300)
for cart, method in (([("6111000000002", 10), ("6111000000004", 3)], "Cash"),
                     ([("6111000000003", 2), ("6111000000006", 1)], "Card"),
                     ([("6111000000001", 4), ("6111000000008", 1)], "Cash")):
    lines = [{"product_id": ids[b], "qty": q, "price": next(p[4] for p in products if p[0] == b)} for b, q in cart]
    quote = db.quote_sale(lines, "sara")
    db.create_sale(lines, method, "sara", 200 if method == "Cash" else 0,
                   expected_lines=[line["line_total"] for line in quote["lines"]])

from pos.dialogs import ReceiptDialog
from pos.main_window import MainWindow

window = MainWindow({"id": 1, "username": "admin", "role": "admin"})
window.resize(1366, 768)
window.show()


from pos import network
network.set_local_preference("till_name", "Caisse 1")  # not this computer's name


def settle():
    for _ in range(5):
        app.processEvents()


def shot(widget, name):
    settle()
    widget.grab().save(str(OUT / name))
    print("saved", OUT / name)


def scan(text):
    window.scan_input.setText(text)
    window.scan_barcode()


def run():
    window.show_page("dashboard"); window.refresh_all()
    shot(window, "dashboard.png")
    window.show_page("checkout")
    for code in ("6*6111000000001", "6111000000004", "2*6111000000002", "6111000000003"):
        scan(code)
    window.set_cash_received(100)
    shot(window, "checkout.png")
    sale_lines = [line for line in window.checkout_quote["lines"]]
    receipt = window.build_receipt(999, [{**item, **line} for item, line in zip(window.cart, sale_lines)],
                                   window.checkout_quote["total"], "Cash", 100.0,
                                   round(100 - window.checkout_quote["total"], 2))
    dialog = ReceiptDialog(receipt, window.t, window)
    dialog.resize(520, 640)
    dialog.show()
    shot(dialog, "receipt.png")
    dialog.close()
    window.show_page("products")
    shot(window, "products.png")
    window.language_box.setCurrentIndex(window.language_box.findData("ar"))
    window.show_page("checkout")
    shot(window, "checkout-arabic.png")
    window.language_box.setCurrentIndex(window.language_box.findData("en"))
    settle()
    window.close()
    cashier_screens()
    supervisor_screens()
    app.quit()


def open_as(user_id, username, role):
    win = MainWindow({"id": user_id, "username": username, "role": role})
    win.resize(1366, 768)
    win.show()
    settle()
    return win


def cashier_screens():
    cashier = open_as(2, "sara", "cashier")
    cashier.show_page("dashboard"); cashier.refresh_all()
    shot(cashier, "cashier-dashboard.png")
    cashier.show_page("checkout")
    cashier.refresh_customer_selector()
    for code in ("3*6111000000003", "6111000000006", "2*6111000000008"):
        cashier.scan_input.setText(code); cashier.scan_barcode()
    cashier.customer_combo.setCurrentIndex(cashier.customer_combo.findData(customer))
    cashier.points_to_redeem, cashier.points_rate = 200, 0.10  # as if "Pay with points" was used for 200 points
    cashier.refresh_cart()
    cashier.set_cash_received(100)
    shot(cashier, "cashier-checkout.png")
    cashier.clear_checkout(); cashier.refresh_cart()
    cashier.show_page("cash"); cashier.refresh_all()
    shot(cashier, "cashier-cash.png")
    cashier.close()


def supervisor_screens():
    supervisor = open_as(3, "youssef", "supervisor")
    supervisor.show_page("home")
    shot(supervisor, "home.png")
    depot = db.create_supplier("Depot Casablanca")
    supervisor.show_page("delivery")
    supervisor.delivery_supplier.setCurrentIndex(supervisor.delivery_supplier.findData(depot))
    supervisor.delivery_note_input.setText("BL-2026-0412")
    for code in ("24*6111000000001", "12*6111000000003"):
        supervisor.delivery_scan_input.setText(code); supervisor.delivery_scan()
    shot(supervisor, "delivery-note.png")
    supervisor.show_page("reports"); supervisor.refresh_reports()
    shot(supervisor, "supervisor-reports.png")
    supervisor.close()


QTimer.singleShot(1500, run)
app.exec()
