"""Receipt printing and cash drawer for this register.

Printer choices are saved per computer (preferences.json), because each register has its own
printer even when all registers share one central database.
"""
import sys

from PySide6.QtGui import QFont, QTextDocument
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo

from . import network
from .checkout_input import cash_drawer_pulse

WIDTHS = {"58 mm (32 characters)": 32, "80 mm (42 characters)": 42, "80 mm small font (48 characters)": 48}


def receipt_printer():
    return str(network.get_local_preference("receipt_printer", "") or "")


def receipt_width():
    try:
        return int(network.get_local_preference("receipt_width", 42))
    except (TypeError, ValueError):
        return 42


def auto_print():
    return bool(network.get_local_preference("auto_print_receipt", False))


def drawer_enabled():
    return bool(network.get_local_preference("open_cash_drawer", False))


def save_preferences(printer, width, auto, drawer):
    network.set_local_preference("receipt_printer", printer or "")
    network.set_local_preference("receipt_width", int(width or 42))
    network.set_local_preference("auto_print_receipt", bool(auto))
    network.set_local_preference("open_cash_drawer", bool(drawer))


def available_printers():
    try:
        return list(QPrinterInfo.availablePrinterNames())
    except Exception:
        return []


def print_text(text, parent=None, *, printer_name=None):
    """Print plain receipt text. Uses the saved printer without a dialog; asks only if none is saved.
    Returns True when the job was sent."""
    printer_name = receipt_printer() if printer_name is None else printer_name
    printer = QPrinter(QPrinter.HighResolution)
    if printer_name:
        printer.setPrinterName(printer_name)
        if not printer.isValid():
            raise RuntimeError(f"Receipt printer '{printer_name}' is not available. Check it in Settings.")
    else:
        dialog = QPrintDialog(printer, parent)
        if dialog.exec() != QPrintDialog.Accepted:
            return False
    document = QTextDocument()
    font = QFont("Consolas" if sys.platform == "win32" else "Monospace")
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(8 if receipt_width() >= 42 else 9)
    document.setDefaultFont(font)
    document.setPlainText(text)
    document.print_(printer)
    return True


def open_cash_drawer(printer_name=None):
    """Send the ESC/POS drawer pulse to the receipt printer. Returns (ok, message)."""
    printer_name = receipt_printer() if printer_name is None else printer_name
    if not printer_name:
        return False, "Choose the receipt printer in Settings to open the cash drawer."
    if sys.platform != "win32":
        return False, "Opening the cash drawer is supported on Windows only."
    try:
        import win32print  # provided by pywin32 (see requirements.txt)
    except ImportError:
        return False, "Install pywin32 (pip install pywin32) to open the cash drawer."
    try:
        handle = win32print.OpenPrinter(printer_name)
        try:
            win32print.StartDocPrinter(handle, 1, ("Cash drawer", None, "RAW"))
            try:
                win32print.StartPagePrinter(handle)
                win32print.WritePrinter(handle, cash_drawer_pulse())
                win32print.EndPagePrinter(handle)
            finally:
                win32print.EndDocPrinter(handle)
        finally:
            win32print.ClosePrinter(handle)
    except Exception as exc:
        return False, f"Could not open the cash drawer: {exc}"
    return True, ""
