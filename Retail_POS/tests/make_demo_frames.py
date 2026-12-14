"""Render the frames of the README demo video from the real app (temporary demo database).

Run on Windows with:  .venv\\Scripts\\python tests\\make_demo_frames.py
Writes PNG frames and scenes.json to ../docs/demo_frames; the video is assembled from them.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["RETAIL_POS_DATA_DIR"] = tempfile.mkdtemp(prefix="retailpos_demo_")
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / "docs" / "demo_frames"
OUT.mkdir(parents=True, exist_ok=True)
for old in OUT.glob("*.png"):
    old.unlink()
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPlainTextEdit, QVBoxLayout

from pos import database as db
from pos.scale_barcodes import build_scale_barcode
from pos.theme import STYLESHEET

app = QApplication(sys.argv)
app.setStyleSheet(STYLESHEET)

db.initialize()
for key, value in {"store_name": "Hanout Salam", "currency": "MAD", "currency_symbol": "DH",
                   "currency_symbol_after": "1", "store_address": "12 Rue Atlas, Casablanca",
                   "tax_id": "ICE 001234567000089", "quick_cash": "20,50,100,200", "default_tax_rate": "20",
                   "loyalty_point_value": "0.10"}.items():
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
ids["tomato"] = db.save_product(None, "2100123000000", "Tomates (kg)", "Fruit & veg", 4.4, 7.95, 80, None, "admin",
                                scale_code="00123", base_unit="kg", tax_rate=0)
SCALE_LABEL = build_scale_barcode("20", "00123", 1235)  # 1.235 kg on the scale's label

db.create_user("sara", "password123", "cashier")
customer = db.create_customer("Fatima Zahra", "0612345678")
with db.connect() as conn:
    conn.execute("UPDATE customers SET points=1250 WHERE id=?", (customer,))
db.open_cash_shift("admin", 200)
db.open_cash_shift("sara", 300)
for seller, cart, method in (("admin", [("6111000000001", 6), ("6111000000004", 2)], "Cash"),
                             ("sara", [("6111000000003", 1), ("6111000000008", 2), ("6111000000002", 4)], "Card"),
                             ("sara", [("6111000000005", 1), ("6111000000006", 2)], "Cash"),
                             ("admin", [("6111000000002", 10), ("6111000000004", 3)], "Cash"),
                             ("sara", [("6111000000003", 2), ("6111000000006", 1)], "Card")):
    lines = [{"product_id": ids[b], "qty": q, "price": next(p[4] for p in products if p[0] == b)} for b, q in cart]
    quote = db.quote_sale(lines, seller)
    db.create_sale(lines, method, seller, 200 if method == "Cash" else 0,
                   expected_lines=[line["line_total"] for line in quote["lines"]])

from pos.auth import LoginDialog
from pos.dialogs import ReceiptDialog
from pos.main_window import MainWindow

scenes = []


def settle():
    for _ in range(6):
        app.processEvents()


def frame(widget, name, caption, seconds, over=None):
    """Save one frame. `over` is the window shown dimmed behind a dialog."""
    settle()
    path = OUT / f"{len(scenes):02d}_{name}.png"
    widget.grab().save(str(path))
    entry = {"file": path.name, "caption": caption, "seconds": seconds}
    if over is not None:
        back = OUT / f"{len(scenes):02d}_{name}_behind.png"
        over.grab().save(str(back))
        entry["behind"] = back.name
    scenes.append(entry)
    print("saved", path.name)


def type_and_scan(win, text, caption, typed_seconds=0.8, after_seconds=1.2):
    win.scan_input.setText(text)
    frame(win, "typed", caption, typed_seconds)
    win.scan_barcode()
    frame(win, "scanned", caption, after_seconds)


def run():
    login = LoginDialog()
    login.username.setText("sara")
    login.password.setText("password123")
    login.show()
    cashier = MainWindow({"id": 2, "username": "sara", "role": "cashier"})
    cashier.resize(1440, 900)
    cashier.show()
    cashier.show_page("checkout")
    cashier.refresh_customer_selector()
    login.raise_()
    frame(login, "login", "Every cashier, supervisor and manager signs in with their own account", 3.2, over=cashier)
    login.close()

    frame(cashier, "register", "The cash register: scan, sell, print", 1.6)
    scan_caption = "Scan barcodes. 3*code adds three at once"
    type_and_scan(cashier, "6111000000003", scan_caption)
    type_and_scan(cashier, "3*6111000000001", scan_caption)
    type_and_scan(cashier, "6111000000008", scan_caption, 0.6, 1.0)
    type_and_scan(cashier, SCALE_LABEL, "Weighing-scale labels: the weight is read from the barcode", 1.0, 2.6)

    cashier.customer_combo.setCurrentIndex(cashier.customer_combo.findData(customer))
    frame(cashier, "customer", "Loyalty customers collect points on every sale", 2.0)
    cashier.points_to_redeem, cashier.points_rate = 200, 0.10  # what "Pay with points" sets for 200 points
    cashier.refresh_cart()
    frame(cashier, "points", "...and can pay part of the sale with them", 2.6)
    cashier.set_cash_received(100)
    frame(cashier, "cash", "Cash, card or other; the change is worked out for you", 2.8)

    lines = cashier.checkout_quote["lines"]
    due = cashier.amount_due()
    receipt = cashier.build_receipt(1042, [{**item, **line} for item, line in zip(cashier.cart, lines)],
                                    cashier.checkout_quote["total"], "Cash", 100.0, round(100 - due, 2),
                                    points=200, points_paid=20.0)
    dialog = ReceiptDialog(receipt, cashier.t, cashier)
    dialog.resize(520, 680)
    dialog.show()
    frame(dialog, "receipt", "Receipts show the TVA by rate, the store's ICE and the points used", 4.2, over=cashier)
    dialog.close()

    cashier.language_box.setCurrentIndex(cashier.language_box.findData("ar"))
    frame(cashier, "arabic", "English, French and Arabic, right to left", 2.8)
    cashier.language_box.setCurrentIndex(cashier.language_box.findData("fr"))
    frame(cashier, "french", "English, French and Arabic, right to left", 2.0)
    cashier.language_box.setCurrentIndex(cashier.language_box.findData("en"))
    settle()
    cashier.close()

    admin = MainWindow({"id": 1, "username": "admin", "role": "admin"})
    admin.resize(1440, 900)
    admin.show()
    admin.show_page("dashboard"); admin.refresh_all()
    frame(admin, "dashboard", "The owner's dashboard: sales, profit, stock value, expiring batches", 3.6)
    admin.show_page("products"); admin.refresh_all()
    frame(admin, "products", "Products, prices, TVA rates, promotions and stock", 3.0)

    z = QDialog(admin)
    z.setWindowTitle(admin.t("End-of-day Z report"))
    z.resize(700, 620)
    layout = QVBoxLayout(z)
    layout.addWidget(QLabel(admin.t("Business date") + "  " + db.get_z_report()["business_date"]))
    text = QPlainTextEdit(admin.format_z_report(db.get_z_report()))
    text.setReadOnly(True)
    layout.addWidget(text, 1)
    z.show()
    frame(z, "zreport", "End of day: the Z report by payment method and TVA rate", 4.2, over=admin)
    z.close()
    admin.close()

    (OUT / "scenes.json").write_text(json.dumps(scenes, indent=1, ensure_ascii=False), encoding="utf-8")
    print("finished", len(scenes), "frames")
    app.quit()


QTimer.singleShot(1500, run)
app.exec()
