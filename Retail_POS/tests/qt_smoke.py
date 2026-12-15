"""Drive the real Qt application headlessly and report what works.

Run with:  set QT_QPA_PLATFORM=offscreen  &&  python tests\\qt_smoke.py
Uses a temporary data folder, never the store's real database. Never prints or opens a drawer.
"""
import os
import sys
import tempfile
import traceback
from pathlib import Path

os.environ["RETAIL_POS_DATA_DIR"] = tempfile.mkdtemp(prefix="retailpos_smoke_")
# Arabic and French results must print even on a Windows console that uses cp1252.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit, QMessageBox, QPushButton

from pos import database as db
from pos import receipts
from pos.theme import STYLESHEET

results = []
dialogs_seen = []
slot_errors = []


def check(name, condition, detail=""):
    results.append((name, bool(condition), detail))
    print(("PASS " if condition else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def step(name):
    def wrap(fn):
        try:
            fn()
        except Exception:
            check(name, False, traceback.format_exc(limit=4).strip().replace("\n", " | "))
        return fn
    return wrap


def press(widget, key):
    """Give the main window focus again (as Windows does after a dialog closes), then press a key."""
    window.raise_()
    window.activateWindow()
    QTest.qWaitForWindowActive(window, 2000)
    widget.setFocus()
    app.processEvents()
    QTest.keyClick(widget, key)
    app.processEvents()


def excepthook(kind, value, tb):
    slot_errors.append("".join(traceback.format_exception(kind, value, tb, limit=4)))
    print("SLOT ERROR:", slot_errors[-1], flush=True)


sys.excepthook = excepthook
app = QApplication(sys.argv)
app.setStyleSheet(STYLESHEET)

# Answer modal dialogs automatically so exec() never blocks.
search_text = {"value": ""}
approval = {"username": "", "password": ""}  # filled into a manager-approval dialog when set
input_value = {"value": None}  # typed into the next number (or text, if a str) prompt when set


def answer_dialogs():
    widget = app.activeModalWidget()
    if widget is None:
        return
    title = widget.windowTitle()
    if isinstance(widget, QMessageBox):
        dialogs_seen.append(f"message: {title} :: {widget.text()[:120]}")
        # Click the button like a person would (done(QMessageBox.Yes) reads as "No" in some Qt versions).
        button = widget.button(QMessageBox.Yes) or widget.button(QMessageBox.Ok) or widget.defaultButton()
        if button is not None:
            button.click()
        else:
            widget.accept()
        return
    if isinstance(widget, QInputDialog):
        dialogs_seen.append(f"input: {title} :: {widget.labelText()[:80]}")
        if isinstance(input_value["value"], str):
            widget.setTextValue(input_value["value"]); input_value["value"] = None
        elif input_value["value"] is not None:
            widget.setDoubleValue(input_value["value"]); input_value["value"] = None
        widget.accept()
        return
    if approval["username"] and hasattr(widget, "username") and hasattr(widget, "password"):
        dialogs_seen.append(f"manager approval: {title}")
        widget.username.setText(approval["username"]); widget.password.setText(approval["password"])
        approval["username"] = ""
        widget.accept()
        return
    edits = widget.findChildren(QLineEdit)
    if search_text["value"] and edits:
        dialogs_seen.append(f"search dialog: {title}")
        edits[0].setText(search_text["value"])
        search_text["value"] = ""
        QTest.keyClick(edits[0], Qt.Key_Return)
        return
    dialogs_seen.append(f"dialog closed: {title}")
    widget.reject()


closer = QTimer()
closer.timeout.connect(answer_dialogs)
closer.start(150)

# Seed a small Moroccan grocery.
db.initialize()
db.set_setting("currency", "MAD")
db.set_setting("currency_symbol", "DH")
db.set_setting("currency_symbol_after", "1")
db.set_setting("store_address", "12 Rue Atlas, Casablanca")
db.set_setting("tax_id", "ICE 001234567000089")
db.set_setting("quick_cash", "20,50,100,200")
water = db.save_product(None, "6111000000001", "Sidi Ali 1.5L", "Drinks", 3, 6.00, 50, None, "admin", tax_rate=20)
db.save_product(None, "6111000000002", "Khobz", "Bakery", 0.5, 1.20, 100, None, "admin", tax_rate=0)
db.save_product(None, "6111000000003", "Atay Sultan 200g", "Grocery", 9, 14.50, 30, None, "admin", tax_rate=20)
db.open_cash_shift("admin", 200)

from pos.auth import ChangePasswordDialog, LoginDialog
from pos.main_window import MainWindow


@step("sign-in and password dialogs open")
def _():
    login = LoginDialog()
    check("sign-in dialog opens and shows the first-login hint", "admin123" in login.error.text(), login.error.text())
    ChangePasswordDialog("admin", forced=True)
    check("change-password dialog opens", True)


window = MainWindow({"id": 1, "username": "admin", "role": "admin"})
window.show()
window.activateWindow()
QTest.qWaitForWindowActive(window, 3000)
app.processEvents()
check("main window opens for an administrator", window.isVisible())


@step("every page opens")
def _():
    for key in list(window.page_map):
        window.show_page(key)
        app.processEvents()
    check(f"all {len(window.page_map)} pages open", not slot_errors, "; ".join(slot_errors)[:300])


@step("checkout")
def _():
    window.show_page("checkout")
    app.processEvents()
    window.scan_input.setText("4*6111000000001"); window.scan_barcode()
    window.scan_input.setText("6111000000002"); window.scan_barcode()
    check("qty*barcode and normal scan fill the cart", [(i["name"], i["qty"]) for i in window.cart] == [("Sidi Ali 1.5L", 4.0), ("Khobz", 1.0)],
          str([(i["name"], i["qty"]) for i in window.cart]))
    check("total and tax shown in DH", window.total_label.text() == "25.20 DH" and "4.00 DH" in window.tax_total_label.text(),
          f"{window.total_label.text()} / {window.tax_total_label.text()}")
    window.scan_input.setText("9999999999999"); window.scan_barcode(); app.processEvents()
    check("unknown barcode shows inline error, no pop-up", window.scan_error.isVisible() and "9999999999999" in window.scan_error.text(),
          window.scan_error.text())
    search_text["value"] = "Atay"
    window.scan_input.setFocus()
    QTest.keyClick(window.scan_input, Qt.Key_F3)
    app.processEvents()
    check("F3 search adds a product by name", any(i["name"] == "Atay Sultan 200g" for i in window.cart),
          str([i["name"] for i in window.cart]))
    if app.platformName() == "offscreen":
        print("SKIP focus returns after the search dialog (the offscreen platform has no window activation)")
    else:
        check("focus returns to the register after the search dialog", app.activeWindow() is window,
              f"active window: {app.activeWindow()!r}")
    window.cart_table.selectRow(1)
    press(window.cart_table, Qt.Key_Delete)
    check("Delete removes the selected line", [i["name"] for i in window.cart] == ["Sidi Ali 1.5L", "Atay Sultan 200g"],
          str([i["name"] for i in window.cart]))
    press(window.scan_input, Qt.Key_F4)
    check("F4 sets cash received to the exact total", abs(window.cash_received.value() - 38.50) < 0.001, str(window.cash_received.value()))
    quick = [window.quick_cash_row.itemAt(i).widget().text() for i in range(window.quick_cash_row.count())]
    check("quick cash buttons built from settings", quick == ["Exact (F4)", "20.00 DH", "50.00 DH", "100.00 DH", "200.00 DH"], str(quick))
    before = len(db.list_sales())
    window.back_to_ticket(); app.processEvents()
    check("while scanning, only the total and Pay show on the side",
          window.pay_button.isVisible() and not window.complete_button.isVisible() and not window.coupon_input.isVisible()
          and window.ticket_total_label.text() == window.total_label.text(), window.ticket_total_label.text())
    press(window.scan_input, Qt.Key_F12)
    check("F12 opens the payment step (no sale yet)", window.payment_mode() and window.complete_button.isVisible()
          and len(db.list_sales()) == before)
    press(window.scan_input, Qt.Key_Escape)
    check("Esc goes back to the ticket", not window.payment_mode() and window.pay_button.isVisible())
    press(window.scan_input, Qt.Key_F4)
    check("F4 opens payment with the exact cash", window.payment_mode() and abs(window.cash_received.value() - 38.50) < 0.001)
    press(window.scan_input, Qt.Key_F12)
    sales = db.list_sales()
    check("F12 in the payment step completes the sale", len(sales) == before + 1, f"{before} -> {len(sales)}")
    check("after the sale the till is back on the ticket", not window.payment_mode())
    sale, items = db.sale_detail(sales[0]["id"])
    check("sale stored with tax and currency", sale["total"] == 38.50 and sale["tax_total"] == 6.42 and sale["currency"] == "MAD",
          f"total {sale['total']} tax {sale['tax_total']} {sale['currency']}")
    text = receipts.format_receipt(sale, items, "RECU", "Merci", duplicate=True, width=42)
    check("receipt has ICE, address and TVA breakdown", "ICE 001234567000089" in text and "TVA 20%" in text and "12 Rue Atlas" in text)
    print(text)


@step("hold and resume")
def _():
    window.scan_input.setText("6111000000002"); window.scan_barcode()
    press(window.scan_input, Qt.Key_F8)
    check("F8 holds the sale", not window.cart and len(db.list_held_sales("admin")) == 1)
    press(window.scan_input, Qt.Key_F9)
    check("F9 resumes the sale", [i["name"] for i in window.cart] == ["Khobz"], str([i["name"] for i in window.cart]))
    press(window.scan_input, Qt.Key_F2)
    check("F2 opens the quantity dialog", any(d.startswith("input:") and "Khobz" in d for d in dialogs_seen), dialogs_seen[-1:])
    window.clear_checkout(); window.refresh_cart()


@step("loyalty points")
def _():
    db.set_setting("loyalty_point_value", "0.10")
    customer = db.create_customer("Fatima", "0600000000")
    with db.connect() as conn:
        conn.execute("UPDATE customers SET points=100 WHERE id=?", (customer,))
    window.refresh_customer_selector(); window.clear_checkout(); window.refresh_cart()
    window.scan_input.setText("2*6111000000001"); window.scan_barcode()
    window.start_payment()  # customer and points are chosen in the payment step
    window.customer_combo.setCurrentIndex(window.customer_combo.findData(customer)); app.processEvents()
    check("Pay with points appears for a registered customer", window.points_button.isVisible())
    window.use_points(); app.processEvents()  # the dialog is accepted with the suggested maximum (100 points)
    check("points reduce the amount due", window.amount_due() == 2.0 and "10.00 DH" in window.points_status.text(),
          f"{window.amount_due()} / {window.points_status.text()}")
    check("big amount-due figure shows what is left after points", window.total_label.text() == "2.00 DH", window.total_label.text())
    window.start_payment(); app.processEvents()
    window.method_buttons["Card"].click(); app.processEvents()
    check("Card button selects card payment", window.payment_combo.currentData() == "Card" and not window.cash_received.isEnabled())
    before = len(db.list_sales())
    press(window.scan_input, Qt.Key_F12)
    sale = db.sale_detail(db.list_sales(1)[0]["id"])[0]
    check("sale saved with points as part of the payment", len(db.list_sales()) == before + 1 and sale["points_redeemed"] == 100 and sale["points_value"] == 10,
          f"{sale['points_redeemed']} / {sale['points_value']}")
    balance = next(c for c in db.list_customers() if c["id"] == customer)["points"]
    check("customer spends 100 points and earns 2 on the 2.00 paid", balance == 2, str(balance))


@step("language switching")
def _():
    for code, expected in (("ar", "بحث عن منتج (F3)"), ("fr", "Rechercher (F3)"), ("en", "Find product (F3)")):
        window.language_box.setCurrentIndex(window.language_box.findData(code))
        app.processEvents()
        check(f"switching to {code} updates the checkout without restart", window.search_button.text() == expected, window.search_button.text())
    window.language_box.setCurrentIndex(window.language_box.findData("ar")); app.processEvents()
    check("Arabic switches layout to right-to-left", window.layoutDirection() == Qt.RightToLeft)
    window.language_box.setCurrentIndex(window.language_box.findData("en")); app.processEvents()


@step("settings, printer and reports")
def _():
    window.show_page("settings"); app.processEvents()
    printers = [window.printer_box.itemText(i) for i in range(window.printer_box.count())]
    check("printer list loads from Windows", len(printers) >= 1, "; ".join(printers))
    window.save_printer_settings()
    window.test_cash_drawer()  # no printer selected -> explanatory message only
    window.save_settings()
    check("settings save without errors", not slot_errors)
    window.open_z_report(); window.open_receipt_lookup(); window.add_product(); window.change_own_password()
    report = db.get_z_report()
    check("Z report includes tax by rate", report["taxes"] and report["taxes"][0]["rate"] == 20.0, str(report.get("taxes")))


@step("cashier window")
def _():
    db.create_user("cashier1", "password123", "cashier")
    cashier = MainWindow({"id": 2, "username": "cashier1", "role": "cashier"})
    cashier.show(); app.processEvents()
    check("cashier window opens with limited pages", set(cashier.page_map) >= {"checkout", "cash", "settings"} and "users" not in cashier.page_map,
          ", ".join(cashier.page_map))
    check("cashier cannot open Returns or Reports", "returns" not in cashier.page_map and "reports" not in cashier.page_map)
    cashier.refresh_dashboard()
    check("cashier dashboard counts only their own sales (none yet)",
          cashier.stat_cards[0][0].text() == "My sales today" and cashier.stat_cards[1][1].text() == "0" and cashier.recent_table.rowCount() == 0,
          f"{cashier.stat_cards[0][0].text()} / {cashier.stat_cards[1][1].text()} / {cashier.recent_table.rowCount()}")
    cashier.close()


@step("supervisor window")
def _():
    db.create_user("super1", "password123", "supervisor")
    supervisor = MainWindow({"id": 3, "username": "super1", "role": "supervisor"})
    supervisor.show(); app.processEvents()
    pages = set(supervisor.page_map)
    check("supervisor gets home, register, returns, reports, delivery notes and Z report pages",
          pages == {"home", "more", "dashboard", "checkout", "cash", "returns", "reports", "delivery", "settings"},
          ", ".join(sorted(pages)))
    check("supervisor changes prices directly", "Override selected price" in [b.text() for b in supervisor.findChildren(QPushButton)])
    check("supervisor role shown in the top bar", "Supervisor" in supervisor.user_label.text(), supervisor.user_label.text())
    supervisor.open_z_report()
    supervisor.refresh_reports(); supervisor.refresh_returns()
    check("supervisor sees every cashier's sales in Reports", supervisor.report_table.rowCount() >= 1, str(supervisor.report_table.rowCount()))
    supervisor.close()


@step("unsellable products at the till")
def _():
    from datetime import date, timedelta
    db.create_user("cashier9", "password123", "cashier")
    db.create_user("super9", "password123", "supervisor")
    bulut = db.save_product(None, "21200662", "Bulut 1.5L", "Home", 15, 23.80, 8, None, "admin", tax_rate=20)
    db.delete_product(bulut)  # switched off, like the BIM till's "not available for sale"
    till = MainWindow({"id": 9, "username": "cashier9", "role": "cashier"})
    till.show(); till.show_page("checkout"); app.processEvents()
    till.scan_input.setText("21200662"); till.scan_barcode(); app.processEvents()
    text = till.sale_problem_text.text()
    check("switched-off product: says why instead of 'not found'", till.sale_problem.isVisible() and "switched off" in text, text)
    check("cashier is told a manager can fix it at this till", "supervisor or administrator" in text, text)
    check("fix button offered", till.sale_fix_button.isVisible() and till.sale_fix_button.text() == "Switch on for sale")
    approval.update(username="super9", password="password123")
    till.sale_fix_button.click()
    for _ in range(10):
        app.processEvents(); QTest.qWait(60)
    check("manager approval at the till switches it on and puts it on the ticket",
          not till.sale_problem.isVisible() and any(item["name"] == "Bulut 1.5L" for item in till.cart),
          f"{till.sale_problem_text.text()} / {[i['name'] for i in till.cart]}")
    fixes = [row for row in db.activity_log(20) if row["action"] == "SALE_FIX"]
    check("the fix is in the activity log with the approver", bool(fixes) and "approved by super9" in fixes[0]["details"],
          str([(row["action"], row["details"]) for row in db.activity_log(5)]))
    till.close()

    lait = db.save_product(None, "21200663", "Lait 1L", "Dairy", 5, 7.50, 0, None, "admin", tax_rate=7)
    manager = MainWindow({"id": 10, "username": "super9", "role": "supervisor"})
    manager.show(); manager.show_page("checkout"); app.processEvents()
    manager.scan_input.setText("21200663"); manager.scan_barcode(); app.processEvents()
    check("no stock: explained, with Correct stock", manager.sale_problem.isVisible() and "no stock" in manager.sale_problem_text.text()
          and manager.sale_fix_button.text() == "Correct stock", manager.sale_problem_text.text())
    check("a manager is not told to call a manager", "supervisor or administrator" not in manager.sale_problem_text.text())
    input_value["value"] = 6
    manager.sale_fix_button.click()
    for _ in range(10):
        app.processEvents(); QTest.qWait(60)
    check("manager corrects the count and the item goes on the ticket",
          any(item["product_id"] == lait for item in manager.cart) and float(db.get_product(lait)["stock"]) == 6)

    yaourt = db.save_product(None, "21200664", "Yaourt", "Dairy", 1, 2.50, 0, None, "admin")
    supplier = db.create_supplier("Centrale Danone")
    db.receive_purchase(supplier, [{"product_id": yaourt, "quantity": 12, "unit_cost": 1,
                                    "expiry_date": (date.today() - timedelta(days=2)).isoformat()}], "admin")
    manager.scan_input.setText("21200664"); manager.scan_barcode(); app.processEvents()
    check("expired stock: refused at the scan, not at payment", manager.sale_problem.isVisible()
          and "expiry date" in manager.sale_problem_text.text() and not manager.sale_fix_button.isVisible(),
          manager.sale_problem_text.text())
    manager.close()


@step("price check")
def _():
    from pos.dialogs import PriceCheckDialog
    dialog = PriceCheckDialog(db.product_sale_status, window)
    dialog.show()
    dialog.code.setText("6111000000003"); dialog.check(); app.processEvents()
    check("price check shows name, price and TVA", dialog.name.text() == "Atay Sultan 200g" and "14.50" in dialog.price.text()
          and "20%" in dialog.details.text(), f"{dialog.name.text()} {dialog.price.text()} {dialog.details.text()}")
    check("price check: sellable product can be added", dialog.add_button.isVisible() and dialog.status.text() == "Can be sold")
    dialog.code.setText("21200664"); dialog.check(); app.processEvents()
    check("price check: expired product says why it cannot be sold", "expiry" in dialog.status.text()
          and not dialog.add_button.isVisible(), dialog.status.text())
    dialog.code.setText("0000000"); dialog.check(); app.processEvents()
    check("price check: unknown code", dialog.status.text() == "No product has this code.")
    dialog.code.setText("6111000000003"); dialog.check(); dialog.add_to_ticket()
    check("Add to ticket returns the code to the register", dialog.add_code == "6111000000003")
    check("Price check button and F6 on the register", window.price_check_button.text() == "Price check (F6)"
          and "F6" in [s.key().toString() for s in window.checkout_shortcuts])


@step("till status line")
def _():
    from pos import network
    from pos.version import VERSION
    network.set_local_preference("till_name", "Caisse 2")
    window.show_page("checkout"); app.processEvents()
    text = window.till_status.text()
    check("status line: till, cashier, shift, mode and version",
          all(part in text for part in ("Caisse 2", "admin", "Shift #", "Single computer", VERSION)), text)


@step("touch mode")
def _():
    from pos import network
    network.set_local_preference("touch_mode", True)
    window.apply_touch_mode(); window.show_page("checkout"); window.clear_checkout(); window.refresh_cart(); app.processEvents()
    check("touch mode shows the number pad", window.touch_panel.isVisible() and not window.shortcut_help.isVisible())
    for key in ["2", "×", *"6111000000003", "enter"]:
        window.keypad_press(key)
    app.processEvents()
    line = next((item for item in window.cart if item["barcode"] == "6111000000003"), None)
    check("number pad: 2 × barcode, Enter adds two", line is not None and line["qty"] == 2, str(window.cart))
    window.keypad_to_cash()
    for key in ["1", "0", "0"]:
        window.keypad_press(key)
    check("number pad types cash received", window.cash_received.value() == 100, str(window.cash_received.value()))
    window.keypad_press("⌫")
    check("backspace on cash", window.cash_received.value() == 10, str(window.cash_received.value()))
    window.cancel_ticket(); app.processEvents()
    check("Cancel ticket empties the ticket after confirming", not window.cart)
    network.set_local_preference("touch_mode", False)
    window.apply_touch_mode(); app.processEvents()
    check("touch mode off hides the pad again", not window.touch_panel.isVisible() and window.shortcut_help.isVisible())


@step("home screen")
def _():
    db.create_user("cashier7", "password123", "cashier")
    till = MainWindow({"id": 7, "username": "cashier7", "role": "cashier"})
    till.show(); app.processEvents()
    check("the till opens on the home screen", till.pages.currentIndex() == till.page_indices["home"])
    keys = [key for key, _, _ in till.home_tiles()]
    check("cashier tiles: no refund, no delivery notes",
          keys == ["checkout", "price_check", "receipt_lookup", "cash", "open_drawer", "lock", "more", "logout"], ", ".join(keys))
    check("tiles are numbered in order", [b.property("tileNumber") for b in till.home_buttons] == list(range(1, 9)))
    check("no page links under the tiles any more", not till.page_map["home"].findChildren(QPushButton, "homeLink"))
    QTest.keyClick(till.page_map["home"], Qt.Key_7); app.processEvents()
    check("More opens a page of tiles: Dashboard and Settings for a cashier",
          till.pages.currentIndex() == till.page_indices["more"] and list(till.more_buttons) == ["dashboard", "settings"],
          ", ".join(till.more_buttons))
    QTest.keyClick(till.page_map["more"], Qt.Key_Escape); app.processEvents()
    check("Esc on More goes back home", till.pages.currentIndex() == till.page_indices["home"])
    check("home status line shows the cashier", "Cashier: cashier7" in till.home_status.text(), till.home_status.text())
    QTest.keyClick(till.page_map["home"], Qt.Key_1); app.processEvents()
    check("key 1 opens Sell", till.pages.currentIndex() == till.page_indices["checkout"])
    till.show_page("home"); app.processEvents()
    QTest.keyClick(till.page_map["home"], Qt.Key_Return); app.processEvents()
    check("Enter opens Sell", till.pages.currentIndex() == till.page_indices["checkout"])
    till.show_page("home"); app.processEvents()
    QTest.keyClick(till.page_map["home"], Qt.Key_4); app.processEvents()
    check("key 4 is the 4th tile shown (Cash management for a cashier)", till.pages.currentIndex() == till.page_indices["cash"])
    till.close()
    boss = MainWindow({"id": 3, "username": "super1", "role": "supervisor"})
    boss.show(); app.processEvents()
    keys = [key for key, _, _ in boss.home_tiles()]
    check("one menu: no left sidebar, the top bar has Home", not hasattr(boss, "sidebar") and boss.top_bar.isVisible())
    check("supervisor's More page: Dashboard, Sales Reports, Settings", list(boss.more_buttons) == ["dashboard", "reports", "settings"],
          ", ".join(boss.more_buttons))
    boss.show_page("more"); QTest.keyClick(boss.page_map["more"], Qt.Key_2); app.processEvents()
    check("a More tile opens its page (key 2 = Sales Reports) and the Home button appears",
          boss.pages.currentIndex() == boss.page_indices["reports"] and boss.home_button.isVisible())
    boss.home_button.click(); app.processEvents()
    check("Home button goes back to the tiles", boss.pages.currentIndex() == boss.page_indices["home"] and not boss.home_button.isVisible())
    boss.show_page("checkout"); boss.raise_(); boss.activateWindow(); QTest.qWaitForWindowActive(boss, 2000)
    boss.scan_input.setFocus(); QTest.keyClick(boss.scan_input, Qt.Key_F10); app.processEvents()
    check("F10 goes home from the register", boss.pages.currentIndex() == boss.page_indices["home"])
    check("supervisor sees all ten tiles, More before Log out",
          keys == ["checkout", "price_check", "returns", "receipt_lookup", "delivery", "cash", "open_drawer", "lock", "more", "logout"], ", ".join(keys))
    boss.show_page("home"); QTest.keyClick(boss.page_map["home"], Qt.Key_0); app.processEvents()
    check("key 0 is the 10th tile (Log out)", not boss.isVisible())
    boss.close()


@step("lock the till")
def _():
    till = MainWindow({"id": 7, "username": "cashier7", "role": "cashier"})
    till.show(); QTest.qWait(1500)  # let the start-of-shift prompts finish first
    till.raise_(); till.activateWindow(); QTest.qWaitForWindowActive(till, 2000)
    till.show_page("checkout"); app.processEvents()
    till.scan_input.setText("6111000000001"); till.scan_barcode(); app.processEvents()
    till.scan_input.setFocus(); app.processEvents()
    QTest.keyClick(till.scan_input, Qt.Key_L, Qt.ControlModifier); app.processEvents()
    check("Ctrl+L locks the till", till.is_locked() and till.lock_overlay.isVisible())
    check("the screen behind is disabled while locked", not till.centralWidget().isEnabled())
    check("lock is in the activity log", db.activity_log(1)[0]["action"] == "TILL_LOCK")
    seen = len(dialogs_seen)
    QTest.keyClick(till.lock_overlay.password, Qt.Key_F6); QTest.keyClick(till.scan_input, Qt.Key_F6)
    app.processEvents(); QTest.qWait(400)
    opened = [d for d in dialogs_seen[seen:] if "Price check" in d]
    check("shortcuts do nothing while locked (F6 opened no price check)", not opened, str(opened))
    till.lock_overlay.password.setText("wrong"); till.lock_overlay.unlock_button.click(); app.processEvents()
    check("wrong password: says so and stays locked", till.is_locked() and "Wrong password." in till.lock_overlay.error.text(),
          till.lock_overlay.error.text())
    till.lock_overlay.username.setText("cashier1"); till.lock_overlay.password.setText("password123")
    till.lock_overlay.unlock_button.click(); app.processEvents()
    check("another cashier cannot unlock", till.is_locked() and "Only cashier7" in till.lock_overlay.error.text(), till.lock_overlay.error.text())
    db.reset_login_failures()
    till.lock_overlay.username.setText("super1"); till.lock_overlay.password.setText("password123")
    QTest.keyClick(till.lock_overlay.password, Qt.Key_Return); app.processEvents()
    check("a supervisor unlocks it (Enter in the password box)", not till.is_locked() and till.centralWidget().isEnabled())
    check("the ticket in progress is still there", any(item["name"] == "Sidi Ali 1.5L" for item in till.cart), str([i["name"] for i in till.cart]))
    entry = db.activity_log(1)[0]
    check("unlock is logged with who unlocked", (entry["action"], entry["details"]) == ("TILL_UNLOCK", "by super1"), str(dict(entry)))
    till.lock_till(); till.lock_overlay.password.setText("password123"); till.lock_overlay.unlock_button.click(); app.processEvents()
    check("the cashier unlocks with their own password; the user box was reset to them",
          not till.is_locked() and till.lock_overlay.username.text() == "cashier7")
    till.clear_checkout()
    from unittest.mock import patch
    from pos import network
    till.lock_till(); app.processEvents()
    check("Log out is not offered while the server answers", not till.lock_overlay.logout_button.isVisible())
    with patch.object(db, "unlock_till", side_effect=network.ServerUnreachable("Cannot reach the POS server: refused")):
        till.lock_overlay.password.setText("password123"); till.lock_overlay.unlock_button.click(); app.processEvents()
    check("server unreachable: says so and offers Log out",
          till.is_locked() and till.lock_overlay.logout_button.isVisible() and "server" in till.lock_overlay.error.text().lower(),
          till.lock_overlay.error.text())
    till.lock_overlay.logout_button.click(); app.processEvents()
    check("Log out from the lock screen closes the till", not till.isVisible())
    till.close()


@step("open drawer with no sale")
def _():
    boss = MainWindow({"id": 3, "username": "super1", "role": "supervisor"})
    boss.show(); QTest.qWait(1500)
    input_value["value"] = "Change for the safe"
    boss.open_drawer_no_sale(); QTest.qWait(400)
    row = db.activity_log(1)[0]
    check("supervisor: reason asked, opening recorded", (row["action"], row["details"]) == ("DRAWER_OPEN", "Change for the safe"), str(dict(row)))
    check("printer missing: told so, opening still recorded",
          any("drawer" in d.lower() and "recorded" in d.lower() for d in dialogs_seen[-3:]), str(dialogs_seen[-3:]))
    boss.close()
    till = MainWindow({"id": 7, "username": "cashier7", "role": "cashier"})
    till.show(); QTest.qWait(1500)
    input_value["value"] = "Customer needs change"
    approval.update(username="super1", password="password123")
    till.open_drawer_no_sale(); QTest.qWait(600)
    row = db.activity_log(1)[0]
    check("cashier: a supervisor approves the opening", row["action"] == "DRAWER_OPEN" and "approved by super1" in row["details"], str(dict(row)))
    report = db.get_z_report()
    check("Z report counts the openings", report["drawer_opens"] >= 2, str(report.get("drawer_opens")))
    till.close()


@step("delivery note")
def _():
    till = MainWindow({"id": 7, "username": "cashier7", "role": "cashier"})
    till.show(); QTest.qWait(1200)
    check("a cashier cannot open Delivery notes", "delivery" not in till.page_map and "delivery" not in till.more_buttons)
    till.close()
    boss = MainWindow({"id": 3, "username": "super1", "role": "supervisor"})
    boss.show(); QTest.qWait(1500)
    from unittest.mock import patch
    with patch.object(db, "supplier_names", return_value=[]):
        boss.show_page("delivery"); app.processEvents()
    check("no supplier yet: says where to add one", "Add a supplier" in boss.delivery_message.text(), boss.delivery_message.text())
    depot = db.create_supplier("Depot")
    boss.refresh_delivery()
    boss.delivery_supplier.setCurrentIndex(boss.delivery_supplier.findData(depot))
    before = db.find_product_by_barcode("6111000000003")["stock"]
    for code in ("12*6111000000003", "12*6111000000003"):
        boss.delivery_scan_input.setText(code); boss.delivery_scan()
    check("same product twice: one line of 24", boss.delivery_table.rowCount() == 1 and boss.delivery_lines[0]["quantity"] == 24,
          str(boss.delivery_lines))
    check("unit cost defaults to the product's cost", boss.delivery_lines[0]["unit_cost"] == 9)
    boss.delivery_scan_input.setText("0000"); boss.delivery_scan()
    check("unknown code: says so, no line added", boss.delivery_table.rowCount() == 1 and "0000" in boss.delivery_message.text(),
          boss.delivery_message.text())
    boss.delivery_note_input.setText("BL-7"); boss.confirm_delivery(); QTest.qWait(300)
    check("confirm: stock goes up by 24", db.find_product_by_barcode("6111000000003")["stock"] == before + 24)
    check("confirmed note appears in past notes, form cleared",
          boss.delivery_history.rowCount() >= 1 and boss.delivery_history.item(0, 1).text() == "BL-7" and not boss.delivery_lines)
    boss.delivery_scan_input.setText("6111000000003"); boss.delivery_scan()
    boss.delivery_note_input.setText("bl-7"); boss.confirm_delivery(); QTest.qWait(300)
    check("same note again is refused and the lines are kept",
          any("already received" in d for d in dialogs_seen[-2:]) and len(boss.delivery_lines) == 1, str(dialogs_seen[-2:]))
    boss.delivery_lines.clear(); boss.refresh_delivery_lines()
    tea = db.find_product_by_barcode("6111000000003")["id"]
    db.save_product_unit(tea, "Carton 12", 12, "16111000000003", "admin")
    boss.delivery_scan_input.setText("2*16111000000003"); boss.delivery_scan()
    check("scanning a carton barcode counts the pieces inside (2 cartons of 12 = 24)",
          len(boss.delivery_lines) == 1 and boss.delivery_lines[0]["quantity"] == 24, str(boss.delivery_lines))
    check("a carton line costs the piece cost, not the carton cost", boss.delivery_lines[0]["unit_cost"] == 9, str(boss.delivery_lines))
    boss.delivery_lines.clear(); boss.refresh_delivery_lines()
    boss.close()


@step("price check from the home screen")
def _():
    window.clear_checkout(); window.show_page("home"); app.processEvents()
    from pos.dialogs import PriceCheckDialog
    original = PriceCheckDialog.exec

    def add_water(dialog):
        dialog.add_code = "6111000000001"
        return 1
    PriceCheckDialog.exec = add_water
    try:
        window.open_price_check(); app.processEvents()
    finally:
        PriceCheckDialog.exec = original
    check("Add to ticket from the home screen opens the register with the item",
          window.pages.currentIndex() == window.page_indices["checkout"] and len(window.cart) == 1)
    window.clear_checkout()


@step("payment step")
def _():
    window.clear_checkout(); window.show_page("checkout"); app.processEvents()
    window.scan_input.setText("6111000000001"); window.scan_barcode()
    window.start_payment(); app.processEvents()
    window.scan_input.setText("6111000000001"); window.scan_barcode(); app.processEvents()
    check("scanning during payment goes back to the ticket", not window.payment_mode() and window.cart[0]["qty"] == 2)
    window.start_payment(); window.cash_received.setValue(20); app.processEvents()
    before = len(db.list_sales())
    edit = window.cash_received.findChild(QLineEdit)
    QTest.keyClick(edit, Qt.Key_Return); app.processEvents()
    check("Enter in cash received completes the sale", len(db.list_sales()) == before + 1 and not window.cart)
    check("price override button is above the ticket", window.override_button.parent() is window.tools_bar)


@step("customer display")
def _():
    from pos import network
    from pos.receipts import money
    from PySide6.QtWidgets import QLabel
    network.set_local_preference("customer_display", "off")
    plain = MainWindow({"id": 7, "username": "cashier7", "role": "cashier"})
    check("off by default: no customer display", plain.customer_display is None)
    plain.close()
    network.set_local_preference("customer_display", "window")
    till = MainWindow({"id": 7, "username": "cashier7", "role": "cashier"})
    till.show(); QTest.qWait(1200)
    shown = till.customer_display
    check("turned on: the display opens in its own window", shown is not None and shown.isVisible())
    check("idle: store name and welcome", shown.mode == "idle" and db.get_setting("store_name") in shown.store_label.text())
    till.show_page("checkout")
    till.scan_input.setText("6111000000001"); till.scan_barcode(); app.processEvents()
    check("scanning shows the item and the amount due",
          shown.mode == "ticket" and shown.last_name.text() == "Sidi Ali 1.5L" and money(till.amount_due()) in shown.due_label.text(),
          f"{shown.mode} {shown.last_name.text()} {shown.due_label.text()}")
    customer = db.create_customer("Nadia Bennani", "0699887766")
    till.refresh_customer_selector()
    till.start_payment()
    till.customer_combo.setCurrentIndex(till.customer_combo.findData(customer)); till.set_cash_received(100); app.processEvents()
    texts = " ".join(label.text() for label in shown.findChildren(QLabel))
    check("payment shows cash and change", shown.mode == "payment" and money(100 - till.amount_due()) in shown.change_label.text(),
          shown.change_label.text())
    check("customer by first name, phone never shown", "Nadia" in texts and "Bennani" not in texts and "0699887766" not in texts)
    shown.thanks_seconds = 0.3
    till.complete_sale(); app.processEvents()
    check("after the sale: thank you and the change", shown.mode == "done" and "Thank you" in shown.message_label.text())
    QTest.qWait(600)
    check("then back to welcome", shown.mode == "idle")
    till.language_box.setCurrentIndex(till.language_box.findData("ar")); app.processEvents()
    check("Arabic till: the display runs right to left in Arabic",
          shown.layoutDirection() == Qt.RightToLeft and shown.message_label.text() == "مرحباً بكم", shown.message_label.text())
    till.language_box.setCurrentIndex(till.language_box.findData("en")); app.processEvents()
    check("back to English: left to right", shown.layoutDirection() == Qt.LeftToRight and shown.message_label.text() == "Welcome")
    till.lock_till(); app.processEvents()
    check("locked till: display says paused", shown.mode == "paused")
    till.finish_unlock(); app.processEvents()
    check("unlocked: display back to welcome", shown.mode == "idle")
    till.close(); app.processEvents()
    check("closing the till closes the display", not shown.isVisible())
    network.set_local_preference("customer_display", "off")
    admin = MainWindow({"id": 1, "username": "admin", "role": "admin"})
    admin.show(); QTest.qWait(800)
    choices = [admin.customer_display_combo.itemData(i) for i in range(admin.customer_display_combo.count())]
    check("settings offer Off, a test window, and each connected screen",
          choices[:2] == ["off", "window"] and all(c.startswith("screen:") for c in choices[2:]), str(choices))
    admin.customer_display_combo.setCurrentIndex(admin.customer_display_combo.findData("window"))
    admin.save_printer_settings(); app.processEvents()
    check("saving turns the display on right away", network.get_local_preference("customer_display") == "window"
          and admin.customer_display is not None and admin.customer_display.isVisible())
    admin.customer_display_combo.setCurrentIndex(admin.customer_display_combo.findData("off"))
    gone = []
    admin.customer_display.destroyed.connect(lambda *_: gone.append(True))
    admin.save_printer_settings(); app.processEvents()
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete); app.processEvents()
    check("saving Off closes and removes it", admin.customer_display is None and gone == [True])
    admin.close()


@step("small screen (1366x768)")
def _():
    # Many shop PCs have 1366x768 screens. After a loyalty payment the payment fields get taller;
    # the amount due, cash received, change and Complete sale must all stay on screen.
    db.set_setting("loyalty_point_value", "0.10")
    customer = db.create_customer("Small Screen", "0611111111")
    with db.connect() as conn:
        conn.execute("UPDATE customers SET points=500 WHERE id=?", (customer,))
    small = MainWindow({"id": 1, "username": "admin", "role": "admin"})
    small.resize(1366, 745); small.show(); small.show_page("checkout")
    small.refresh_customer_selector()
    product = db.search_products("")[0]
    small.scan_input.setText(str(product["barcode"])); small.scan_barcode()
    small.customer_combo.setCurrentIndex(small.customer_combo.findData(customer))
    small.points_to_redeem, small.points_rate = 1, 0.10
    small.refresh_cart(); small.set_cash_received(100)
    for _ in range(5):
        app.processEvents()

    def on_screen(widget):
        top = widget.mapTo(small, widget.rect().topLeft()).y()
        return widget.isVisible() and top >= 0 and top + widget.height() <= small.height() \
            and widget.visibleRegion().boundingRect().height() >= widget.height() - 1

    for name in ("total_label", "points_status", "cash_received", "change_label", "complete_button"):
        check(f"1366x768 with points: {name} fully visible", on_screen(getattr(small, name)))
    small.close()


window.close()
app.processEvents()
check("no errors raised inside Qt event handlers", not slot_errors, " || ".join(slot_errors)[:500])
print("\nDialogs answered automatically:")
for entry in dialogs_seen:
    print("  " + entry)
failed = [r for r in results if not r[1]]
print(f"\nRESULT: {len(results) - len(failed)} passed, {len(failed)} failed")
sys.exit(1 if failed else 0)
