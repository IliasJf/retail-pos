"""Check that a built copy of Retail POS really works: `RetailPOS.exe --self-test report.txt`.

Runs the real program without showing a window, on a temporary database that is thrown away:
it opens the main window, makes a sale, renders a receipt to PDF and a barcode label to PNG,
and checks that the bundled camera, image and printer libraries load. It never prints or opens
a cash drawer. The exit code is 0 when every check passes, 1 otherwise.
"""
import sys
import tempfile
import traceback
from pathlib import Path


def run(report_path):
    lines, failures, skipped = [], [], []
    work = Path(tempfile.mkdtemp(prefix="retailpos_selftest_files_"))

    def check(name, fn):
        try:
            detail = fn()
            lines.append(f"PASS {name}" + (f"  [{detail}]" if detail else ""))
        except Exception:
            failures.append(name)
            lines.append(f"FAIL {name}\n" + traceback.format_exc())

    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv[:1])
    state = {}

    def start():
        from pos import database as db
        from pos.theme import STYLESHEET
        app.setStyleSheet(STYLESHEET)
        db.initialize()
        db.set_setting("currency_symbol", "DH")
        db.set_setting("currency_symbol_after", "1")
        state["db"] = db
        state["pid"] = db.save_product(None, "6111000000001", "Self-test water 1.5L", "Drinks", 3, 6, 50, None, "admin", tax_rate=20)
        db.open_cash_shift("admin", 100)
        return f"database in {db.DB_PATH.parent}"

    def window():
        from pos.main_window import MainWindow
        win = MainWindow({"id": 1, "username": "admin", "role": "admin"})
        win.show()
        app.processEvents()
        state["window"] = win
        return f"{len(win.page_map)} pages"

    def sale():
        win, db = state["window"], state["db"]
        win.scan_input.setText("3*6111000000001")
        win.scan_barcode()
        quote = win.checkout_quote
        assert quote and quote["total"] == 18, f"unexpected total {quote and quote['total']}"
        lines_ = [line["line_total"] for line in quote["lines"]]
        sale_id, total, change = db.create_sale([dict(item) for item in win.cart], "Cash", "admin", 20, expected_lines=lines_)
        assert change == 2, f"unexpected change {change}"
        state["sale_id"] = sale_id
        return f"sale #{sale_id}: {total:.2f} DH, change {change:.2f}"

    def receipt_pdf():
        from PySide6.QtGui import QTextDocument
        from PySide6.QtPrintSupport import QPrinter
        from pos.receipts import format_receipt
        sale_, items = state["db"].sale_detail(state["sale_id"])
        text = format_receipt(sale_, items, "RECEIPT", "Thank you", duplicate=True)
        assert "TVA 20%" in text
        printer = QPrinter(QPrinter.HighResolution)
        printer.setOutputFormat(QPrinter.PdfFormat)
        target = work / "receipt.pdf"
        printer.setOutputFileName(str(target))
        document = QTextDocument()
        document.setPlainText(text)
        document.print_(printer)
        assert target.stat().st_size > 500, "receipt PDF is empty"
        return f"{target.stat().st_size} bytes"

    def barcode_label():
        from barcode import get as get_barcode
        from barcode.writer import ImageWriter
        saved = get_barcode("code128", "6111000000001", writer=ImageWriter()).save(str(work / "label"))
        assert Path(saved).stat().st_size > 500, "barcode image is empty"
        return Path(saved).name

    def camera_library():
        import cv2
        return f"OpenCV {cv2.__version__}"

    def image_library():
        from PIL import Image
        from pos.images import save_product_image
        source = work / "photo.png"
        Image.new("RGB", (64, 64), (30, 120, 80)).save(source)
        return save_product_image(str(source))

    def printers():
        from pos import printing
        names = printing.available_printers()
        if sys.platform == "win32":
            import win32print  # needed to open the cash drawer
            win32print.EnumPrinters(2)
        return f"{len(names)} printer(s) visible"

    def languages():
        win = state["window"]
        for code, expected in (("ar", "بحث عن منتج (F3)"), ("fr", "Rechercher (F3)"), ("en", "Find product (F3)")):
            win.language_box.setCurrentIndex(win.language_box.findData(code))
            app.processEvents()
            assert win.search_button.text() == expected, f"{code}: {win.search_button.text()}"
        return "English, French, Arabic"

    def roles():
        from pos.main_window import MainWindow
        db = state["db"]
        db.create_user("selftest_sup", "password123", "supervisor")
        sup = MainWindow({"id": 2, "username": "selftest_sup", "role": "supervisor"})
        pages = set(sup.page_map)
        sup.close()
        assert "reports" in pages and "users" not in pages, pages
        return "supervisor pages ok"

    # (name, check, the earlier checks it needs). Library checks always run, so one report lists every missing piece.
    plan = (("start and database", start, ()), ("main window", window, ("start and database",)),
            ("sale with tax and change", sale, ("main window",)), ("receipt to PDF", receipt_pdf, ("sale with tax and change",)),
            ("barcode label image", barcode_label, ()), ("camera library", camera_library, ()),
            ("product photo", image_library, ("start and database",)), ("printer libraries", printers, ()),
            ("languages", languages, ("main window",)), ("user roles", roles, ("main window",)))
    for name, fn, needs in plan:
        missing = [need for need in needs if need in failures or need in skipped]
        if missing:
            skipped.append(name)
            lines.append(f"SKIP {name} (needs: {', '.join(missing)})")
            continue
        check(name, fn)

    if "window" in state:
        state["window"].close()
    passed = sum(line.startswith("PASS") for line in lines)
    summary = f"RESULT: {passed} passed, {len(failures)} failed, {len(skipped)} skipped"
    report = "\n".join(["Retail POS self-test", f"Python {sys.version.split()[0]}", *lines, summary]) + "\n"
    Path(report_path).write_text(report, encoding="utf-8")
    try:
        print(report)
    except Exception:  # a windowed build has no console
        pass
    return 1 if failures or skipped else 0
