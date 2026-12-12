"""Administrator and cashier dashboard."""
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
from ..receipts import format_receipt, money
from ..theme import STYLESHEET
from .. import network
from ..scale_barcodes import decode_scale_barcode, parse_prefix_rules


class DashboardScreen:
    """Mixed into MainWindow; uses its shared state and helpers."""

    def _make_dashboard(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        dashboard = QWidget()
        layout = QVBoxLayout(dashboard)
        layout.setContentsMargins(0, 0, 12, 0)
        layout.setSpacing(18)
        scroll.setWidget(dashboard)
        outer.addWidget(scroll)
        self.welcome = QLabel(); self.welcome.setStyleSheet("font-size:18px;font-weight:600")
        self.overview = QLabel(); self.overview.setStyleSheet("color:#64748b")
        self.welcome.hide()
        self.overview.hide()
        cards = QGridLayout(); self.stat_cards = []
        card_keys = ["today_sales", "transactions", "product_count", "low_stock"]
        if self.is_admin():
            card_keys += ["gross_profit_today", "stock_value", "expiring_batches", "supplier_balance"]
        self.dashboard_card_keys = card_keys
        for index, key in enumerate(card_keys):
            frame = QFrame()
            frame.setObjectName("statCard")
            frame.setProperty("emphasis", index == 0)
            box = QVBoxLayout(frame)
            box.setContentsMargins(16, 16, 16, 16)
            box.setSpacing(8)
            title = QLabel(); title.setObjectName("cardTitle"); value = QLabel("0"); value.setObjectName("cardValue")
            box.addWidget(title); box.addWidget(value)
            cards.addWidget(frame, index // 4, index % 4)
            self.stat_cards.append((title, value))
        layout.addLayout(cards)

        if self.is_admin():
            panel_grid = QGridLayout()
            self.recent_table = self._new_table(["Sale", "Date", "Payment", "Total", "Cashier"])
            self.dashboard_low_table = self._new_table(["Product", "Barcode", "Stock"])
            self.dashboard_expiry_table = self._new_table(["Product", "Batch", "Expiry", "Qty", "Days"])
            self.dashboard_top_table = self._new_table(["Product", "Qty sold", "Revenue"])
            self.dashboard_daily_table = self._new_table(["Date", "Sales"])
            for table in (self.recent_table, self.dashboard_low_table, self.dashboard_expiry_table, self.dashboard_top_table, self.dashboard_daily_table):
                table.setObjectName("panelTable")
                table.setMinimumHeight(210)
                table.verticalHeader().setDefaultSectionSize(40)
            self.recent_table.setMinimumHeight(240)
            panels = [("dashboard_recent", self.recent_table), ("dashboard_low", self.dashboard_low_table),
                      ("dashboard_expiry", self.dashboard_expiry_table), ("dashboard_top", self.dashboard_top_table),
                      ("dashboard_trend", self.dashboard_daily_table)]
            self.dashboard_groups = []
            for index, (title_key, table) in enumerate(panels):
                group = QGroupBox(); group_layout = QVBoxLayout(group); group_layout.addWidget(table)
                if index == 0:
                    panel_grid.addWidget(group, 0, 0, 1, 2)
                else:
                    panel_grid.addWidget(group, 1 + (index - 1) // 2, (index - 1) % 2)
                self.dashboard_groups.append((group, title_key))
            layout.addLayout(panel_grid, 1)
        else:
            self.recent_table = self._new_table(["Sale", "Date", "Payment", "Total", "Cashier"])
            layout.addWidget(self.recent_table, 1)
        self.page_map["dashboard"] = page

    def refresh_dashboard(self):
        threshold = int(db.get_setting("low_stock_threshold", "5"))
        if self.is_admin():
            data = db.admin_dashboard_data(threshold)
            keys = ["today_sales", "transactions", "products", "low_stock", "gross_profit_today", "stock_value", "expiring_batches", "supplier_balance"]
            values = [money(data["today_sales"]), str(data["transactions"]), str(data["products"]), str(data["low_stock"]),
                      money(data["gross_profit_today"]), money(data["stock_value"]), str(data["expiring_batches"]), money(data["supplier_balance"])]
            title_keys = ["today_sales", "transactions", "product_count", "low_stock", "gross_profit_today", "stock_value", "expiring_batches", "supplier_balance"]
            for (title, value), title_key, value_text in zip(self.stat_cards, title_keys, values):
                title.setText(self.t(title_key)); value.setText(value_text)
            self._fill_table(self.recent_table, data["recent"], lambda r: [f"#{r['id']}", r["created_at"], r["payment_method"], money(r["total"]), r["cashier"]])
            self._fill_table(self.dashboard_low_table, data["low_rows"], lambda r: [r["name"], r["barcode"] or "—", f"{r['stock']:g}"])
            self._fill_table(self.dashboard_expiry_table, data["expiring_rows"], lambda r: [r["product_name"], r["batch_number"], r["expiry_date"], f"{r['quantity_remaining']:g}", ("EXPIRED" if int(r["days_left"]) < 0 else str(r["days_left"]))])
            self._fill_table(self.dashboard_top_table, data["top_products"], lambda r: [r["product_name"], f"{r['qty']:g}", money(r["revenue"])])
            self._fill_table(self.dashboard_daily_table, data["daily_sales"], lambda r: [r["day"], money(r["total"])])
        else:
            own = self.current_user["username"] if self.current_user.get("role") == "cashier" else None
            today, transactions, products, low, recent = db.dashboard_data(threshold, cashier=own)
            values = [money(today), str(transactions), str(products), str(low)]
            for (_, value), val in zip(self.stat_cards, values): value.setText(val)
            self._fill_table(self.recent_table, recent, lambda r: [f"#{r['id']}", r["created_at"], r["payment_method"], money(r["total"]), r["cashier"]])
