"""Render the frames of the README demo video from the real app (temporary demo database).

Run with:  QT_SCALE_FACTOR=1.25 python tests/make_demo_frames.py   (offscreen works: QT_QPA_PLATFORM=offscreen)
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
db.create_user("youssef", "password123", "supervisor")
depot = db.create_supplier("Depot Casablanca")
from pos import network
network.set_local_preference("till_name", "Caisse 1")  # not the name of the computer that renders the frames
customer = db.create_customer("Fatima Zahra", "0612345678")
with db.connect() as conn:
    conn.execute("UPDATE customers SET points=1250 WHERE id=?", (customer,))
db.open_cash_shift("admin", 200)
db.open_cash_shift("sara", 300)
db.open_cash_shift("youssef", 0)  # no "open a shift?" question in the middle of the demo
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
from pos.dialogs import PriceCheckDialog, ReceiptDialog
from pos.main_window import MainWindow

scenes = []


def settle():
    for _ in range(6):
        app.processEvents()


def frame(widget, name, caption, seconds, over=None, poster=False):
    """Save one frame. `over` is the window shown dimmed behind a dialog."""
    settle()
    path = OUT / f"{len(scenes):02d}_{name}.png"
    widget.grab().save(str(path))
    entry = {"file": path.name, "caption": caption, "seconds": seconds, "poster": poster}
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


def window(user_id, username, role):
    win = MainWindow({"id": user_id, "username": username, "role": role})
    win.resize(1600, 900)
    win.show()
    return win


def run():
    login = LoginDialog()
    login.username.setText("sara")
    login.password.setText("password123")
    login.show()
    cashier = window(2, "sara", "cashier")
    cashier.refresh_customer_selector()
    login.raise_()
    frame(login, "login", "Every cashier, supervisor and manager signs in with their own account", 3.0, over=cashier)
    login.close()

    cashier.show_page("home")
    frame(cashier, "home", "One menu: numbered tiles. Press 1 or Enter to sell", 3.2)
    cashier.show_page("checkout")
    frame(cashier, "register", "The register: scan, and the side shows only what is due", 1.6)
    scan_caption = "Scan barcodes. 3*code adds three at once"
    type_and_scan(cashier, "6111000000003", scan_caption)
    type_and_scan(cashier, "3*6111000000001", scan_caption)
    type_and_scan(cashier, "6111000000008", scan_caption, 0.6, 1.0)
    type_and_scan(cashier, SCALE_LABEL, "Weighing-scale labels: the weight is read from the barcode", 1.0, 2.4)

    cashier.scan_input.setText("6111000000005")
    check = PriceCheckDialog(db.product_sale_status, cashier)
    check.code.setText("6111000000005"); check.check()
    check.show()
    frame(check, "pricecheck", "F6 price check: price, TVA, stock and offers, without touching the ticket", 3.0, over=cashier)
    check.close()
    cashier.scan_input.clear()

    cashier.start_payment()
    frame(cashier, "pay", "Pay (F12): Cash, Card or Other", 2.2)
    cashier.customer_combo.setCurrentIndex(cashier.customer_combo.findData(customer))
    cashier.points_to_redeem, cashier.points_rate = 200, 0.10  # what "Pay with points" sets for 200 points
    cashier.refresh_cart()
    frame(cashier, "points", "Loyalty customers collect points and can pay with them", 2.6)
    cashier.set_cash_received(100)
    frame(cashier, "cash", "The change is worked out; F12 or Enter completes the sale", 2.8, poster=True)

    lines = cashier.checkout_quote["lines"]
    due = cashier.amount_due()
    receipt = cashier.build_receipt(1042, [{**item, **line} for item, line in zip(cashier.cart, lines)],
                                    cashier.checkout_quote["total"], "Cash", 100.0, round(100 - due, 2),
                                    points=200, points_paid=20.0)
    dialog = ReceiptDialog(receipt, cashier.t, cashier)
    dialog.resize(520, 680)
    dialog.show()
    frame(dialog, "receipt", "Receipts show the TVA by rate, the store's ICE and the points used", 4.0, over=cashier)
    dialog.close()

    cashier.lock_till()
    frame(cashier, "lock", "Ctrl+L locks the till while you step away; the ticket waits", 2.8)
    cashier.finish_unlock()
    cashier.clear_checkout()

    cashier.show_page("home")
    cashier.language_box.setCurrentIndex(cashier.language_box.findData("ar"))
    frame(cashier, "arabic", "English, French and Arabic, right to left", 2.6)
    cashier.language_box.setCurrentIndex(cashier.language_box.findData("fr"))
    frame(cashier, "french", "English, French and Arabic, right to left", 1.8)
    cashier.language_box.setCurrentIndex(cashier.language_box.findData("en"))
    settle()
    cashier.close()

    boss = window(3, "youssef", "supervisor")
    boss.show_page("delivery")
    boss.delivery_supplier.setCurrentIndex(boss.delivery_supplier.findData(depot))
    boss.delivery_note_input.setText("BL-2026-0412")
    for code in ("48*6111000000001", "24*6111000000004", "12*6111000000003"):
        boss.delivery_scan_input.setText(code); boss.delivery_scan()
    frame(boss, "delivery", "Supervisors receive delivery notes: scan the cartons, confirm", 3.4)
    boss.close()

    admin = window(1, "admin", "admin")
    admin.show_page("more")
    frame(admin, "more", "More: every other page, as tiles", 2.4)
    admin.show_page("dashboard"); admin.refresh_all()
    frame(admin, "dashboard", "The owner's dashboard: sales, profit, stock value, expiring batches", 3.2)

    z = QDialog(admin)
    z.setWindowTitle(admin.t("End-of-day Z report"))
    z.resize(700, 620)
    layout = QVBoxLayout(z)
    layout.addWidget(QLabel(admin.t("Business date") + "  " + db.get_z_report()["business_date"]))
    text = QPlainTextEdit(admin.format_z_report(db.get_z_report()))
    text.setReadOnly(True)
    layout.addWidget(text, 1)
    z.show()
    frame(z, "zreport", "End of day: the Z report by payment method and TVA rate", 4.0, over=admin)
    z.close()
    admin.close()

    (OUT / "scenes.json").write_text(json.dumps(scenes, indent=1, ensure_ascii=False), encoding="utf-8")
    print("finished", len(scenes), "frames")
    app.quit()


QTimer.singleShot(1500, run)
app.exec()
