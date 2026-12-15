"""Cash shifts: open, cash in/out and close with counted cash."""
import uuid
import csv
import tempfile
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import Qt, QDate, QTimer, QUrl
from PySide6.QtGui import QPixmap, QIcon, QTextDocument
from PySide6.QtPrintSupport import QPrinter, QPrintDialog
from PySide6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton,
    QFrame, QComboBox, QStackedWidget, QLineEdit, QTableWidget, QTableWidgetItem, QHeaderView,
    QMessageBox, QDoubleSpinBox, QSpinBox, QFileDialog, QInputDialog, QFormLayout, QDialog,
    QAbstractItemView, QDateEdit, QCheckBox, QGridLayout, QGroupBox, QPlainTextEdit, QScrollArea, QSizePolicy, QToolButton)
from .. import database as db
from ..auth import ChangePasswordDialog
from ..i18n import TRANSLATIONS
from ..dialogs import ProductDialog, UserDialog, ReceiptDialog, PromotionDialog, SupervisorApprovalDialog
from ..images import save_product_image, absolute_image_path, remove_product_image
from ..paths import BACKUP_DIR
from ..receipts import format_receipt, money, currency_symbol
from ..theme import STYLESHEET
from .. import network
from ..scale_barcodes import decode_scale_barcode, parse_prefix_rules


class CashScreen:
    """Mixed into MainWindow; uses its shared state and helpers."""

    def _make_cash(self):
        page = QWidget(); layout = QVBoxLayout(page)
        self.cash_status = QLabel(); self.cash_status.setStyleSheet("font-size:16px;font-weight:600;background:white;padding:16px;border-radius:10px")
        layout.addWidget(self.cash_status)
        row = QHBoxLayout()
        self.open_shift_button = self._tt(QPushButton(), "Open shift"); self.open_shift_button.setObjectName("primary"); self.open_shift_button.clicked.connect(self.open_shift)
        self.cash_in_button = self._tt(QPushButton(), "Cash in"); self.cash_in_button.setObjectName("secondary"); self.cash_in_button.clicked.connect(lambda: self.record_cash_movement("CASH_IN"))
        self.cash_out_button = self._tt(QPushButton(), "Cash out"); self.cash_out_button.setObjectName("secondary"); self.cash_out_button.clicked.connect(lambda: self.record_cash_movement("CASH_OUT"))
        self.close_shift_button = self._tt(QPushButton(), "Close shift / count cash"); self.close_shift_button.setObjectName("danger"); self.close_shift_button.clicked.connect(self.close_shift)
        self.open_drawer_button = self._tt(QPushButton(), "Open drawer (no sale)"); self.open_drawer_button.setObjectName("secondary"); self.open_drawer_button.clicked.connect(self.open_drawer_no_sale)
        for b in (self.open_shift_button, self.cash_in_button, self.cash_out_button, self.open_drawer_button, self.close_shift_button): row.addWidget(b)
        row.addStretch(); layout.addLayout(row)
        self.shift_table = self._new_table(["Shift", "Cashier", "Opened", "Opening", "Counted", "Variance", "Status"])
        layout.addWidget(self.shift_table, 1); self.page_map["cash"] = page

    def open_drawer_no_sale(self):
        """Open the cash drawer without a sale: a reason, a supervisor's approval for cashiers, and a log entry."""
        title = self.t("Open drawer")
        reason, ok = QInputDialog.getText(self, title, self.t("Why is the drawer opened?"))
        if not ok:
            return
        approver = password = None
        if not self.is_manager():
            dialog = SupervisorApprovalDialog(self.t("Open the cash drawer with no sale") + f"\n{reason}", self.t("Approve"), self)
            if dialog.exec() != QDialog.Accepted:
                return
            approver, password = dialog.username.text(), dialog.password.text()
        try:
            db.record_drawer_open(self.current_user["username"], self.current_user.get("role"), reason, approver, password)
        except Exception as exc:
            QMessageBox.warning(self, title, self.t(str(exc)))
            return
        from .. import printing
        opened, message = printing.open_cash_drawer()
        if not opened:  # the opening is recorded first, so a printer problem never loses the log entry
            QMessageBox.information(self, title, self.t(message) + "\n" + self.t("The opening was recorded."))
        self.refresh_cash()

    # --- Cash register shifts and reconciliation ----------------------------
    def ensure_cash_shift(self):
        try:
            if db.active_shift(self.current_user["username"]):
                self.refresh_cash(); return
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), str(exc)); return
        answer = QMessageBox.question(self, self.t("Cash register"), self.t("No open cash shift was found. Open a shift now?"), QMessageBox.Yes | QMessageBox.No)
        if answer == QMessageBox.Yes:
            self.open_shift()
        else:
            self.refresh_cash()

    def refresh_cash(self):
        if not hasattr(self, "cash_status"): return
        try:
            shift = db.active_shift(self.current_user["username"])
            if shift:
                summary = db.cash_shift_summary(shift["id"])
                self.cash_status.setText(
                    f"OPEN SHIFT #{shift['id']} · {self.current_user['username']}\n"
                    f"Opening float: {money(shift['opening_cash'])} · Expected cash now: {money(summary['expected_cash'])}\n"
                    f"Cash sales: {money(summary['cash_sales'])} · Cash in: {money(summary['cash_in'])} · Cash out/refunds: {money(summary['cash_out'] + summary['cash_refunds'])}"
                    f" · Drawer opened with no sale: {summary.get('drawer_opens', 0)}"
                )
            else:
                self.cash_status.setText(self.t("No open shift for this user. Open a shift and enter the starting cash float before selling."))
            rows = db.list_cash_shifts()
            if not self.is_manager(): rows = [r for r in rows if r["cashier"] == self.current_user["username"]]
            self._fill_table(self.shift_table, rows, lambda r: [r["id"], r["cashier"], r["opened_at"], money(r["opening_cash"]), money(r["counted_cash"] or 0), money(r["variance"] or 0), r["status"]])
        except Exception as exc:
            self.cash_status.setText(f"Cash register unavailable: {exc}")

    def open_shift(self):
        if db.active_shift(self.current_user["username"]):
            QMessageBox.information(self, self.t("Cash register"), self.t("You already have an open shift.")); self.refresh_cash(); return
        amount, ok = QInputDialog.getDouble(self, self.t("Open cash shift"), f"Opening cash float ({currency_symbol()})", 0, 0, 999999999, 2)
        if not ok: return
        try: shift_id = db.open_cash_shift(self.current_user["username"], amount)
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        QMessageBox.information(self, self.t("Cash register"), f"Shift #{shift_id} opened with {money(amount)}.")
        self.refresh_cash(); self.show_page("checkout")

    def record_cash_movement(self, movement_type):
        amount, ok = QInputDialog.getDouble(self, self.t("Cash movement"), f"Amount ({currency_symbol()})", 0, 0.01, 999999999, 2)
        if not ok: return
        note, ok = QInputDialog.getText(self, self.t("Cash movement"), self.t("Reason / note"))
        if not ok: return
        try: db.cash_movement(self.current_user["username"], movement_type, amount, note)
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_cash()

    def close_shift(self):
        shift = db.active_shift(self.current_user["username"])
        if not shift:
            QMessageBox.information(self, self.t("Cash register"), self.t("There is no open shift to close.")); return
        summary = db.cash_shift_summary(shift["id"])
        expected = float(summary["expected_cash"])
        counted, ok = QInputDialog.getDouble(self, self.t("Close shift"), f"Count the cash in the drawer.\nExpected cash: {money(expected)}\n\nCounted cash ({currency_symbol()})", expected, 0, 999999999, 2)
        if not ok: return
        try: result = db.close_cash_shift(self.current_user["username"], counted)
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        QMessageBox.information(self, self.t("Shift closing"), f"Shift #{result['shift_id']} closed.\nExpected: {money(result['expected_cash'])}\nCounted: {money(result['counted_cash'])}\nDifference: {money(result['variance'])}")
        self.refresh_cash()
