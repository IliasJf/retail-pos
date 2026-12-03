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
from . import database as db
from .auth import ChangePasswordDialog
from .i18n import TRANSLATIONS
from .dialogs import ProductDialog, UserDialog, ReceiptDialog, PromotionDialog, SupervisorApprovalDialog
from .images import save_product_image, absolute_image_path, remove_product_image
from .paths import BACKUP_DIR
from .receipts import format_receipt, money
from .theme import STYLESHEET
from . import network
from .scale_barcodes import decode_scale_barcode, parse_prefix_rules


class MainWindow(QMainWindow):
    def __init__(self, current_user):
        super().__init__()
        self.current_user = current_user
        self.language = db.get_setting("language", "en")
        if self.language not in TRANSLATIONS:
            self.language = "en"
        self.cart = []
        self.checkout_quote = None
        self.applied_coupon = ""
        self.current_held_id = None
        self.current_held_revision = 0
        self.current_held_note = ""
        self.hold_request_id = None
        self.setMinimumSize(1080, 690)
        self.resize(1320, 820)
        self._build_ui()
        self._translate_ui()
        self.refresh_all()
        if self.current_user["role"] == "cashier":
            self.show_page("checkout")
        # Cashiers need an opening float before their first sale in a shift.
        QTimer.singleShot(250, self.ensure_cash_shift)
        QTimer.singleShot(1800, self.maybe_auto_backup)

    def t(self, key):
        return TRANSLATIONS[self.language].get(key, TRANSLATIONS["en"].get(key, key))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "cart_table"):
            self.cart_table.setColumnHidden(1, self.width() < 1360)

    def is_admin(self):
        return self.current_user.get("role") == "admin"

    def require_admin(self):
        if not self.is_admin():
            QMessageBox.warning(self, self.t("app"), self.t("admin_only"))
            return False
        return True

    def _build_ui(self):
        root = QWidget(); self.setCentralWidget(root)
        outer = QHBoxLayout(root); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)
        self.sidebar = QFrame(); self.sidebar.setObjectName("sidebar"); self.sidebar.setFixedWidth(265)
        side = QVBoxLayout(self.sidebar); side.setContentsMargins(16, 22, 16, 18)
        self.brand = QLabel("RETAIL POS"); self.brand.setObjectName("brand"); side.addWidget(self.brand)
        self.user_label = QLabel(); self.user_label.setObjectName("userLabel"); self.user_label.setWordWrap(True); side.addSpacing(16)
        self.nav_buttons = {}
        self.nav_groups = {}
        navigation = QWidget()
        navigation.setObjectName("navigation")
        navigation_layout = QVBoxLayout(navigation)
        navigation_layout.setContentsMargins(0, 0, 0, 0)
        navigation_layout.setSpacing(18)
        self.navigation_scroll = QScrollArea()
        self.navigation_scroll.setWidgetResizable(True)
        self.navigation_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.navigation_scroll.setFrameShape(QFrame.NoFrame)
        self.navigation_scroll.setWidget(navigation)
        side.addWidget(self.navigation_scroll, 1)
        groups = [
            ("nav_store", ["dashboard", "checkout", "cash", "returns"]),
            ("nav_stock", ["products", "inventory", "stocktake", "expiry", "labels"]),
            ("nav_business", ["customers", "suppliers", "purchases", "reports", "finance"]),
            ("nav_system", ["activity", "users", "settings"]),
        ]
        allowed = {"dashboard", "checkout", "cash", "settings"} if not self.is_admin() else None
        for group_key, keys in groups:
            keys = [key for key in keys if allowed is None or key in allowed]
            if not keys:
                continue
            section = QWidget()
            section_layout = QVBoxLayout(section)
            section_layout.setContentsMargins(0, 0, 0, 0)
            section_layout.setSpacing(6)
            heading = QToolButton()
            heading.setObjectName("navHeading")
            heading.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            heading.setCheckable(True)
            heading.setChecked(True)
            heading.setArrowType(Qt.DownArrow)
            heading.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            section_layout.addWidget(heading)
            items = QWidget()
            items_layout = QVBoxLayout(items)
            items_layout.setContentsMargins(0, 0, 0, 0)
            items_layout.setSpacing(3)
            section_layout.addWidget(items)
            heading.toggled.connect(items.setVisible)
            heading.toggled.connect(lambda expanded, h=heading: h.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow))
            self.nav_groups[group_key] = (heading, items, keys)
            for key in keys:
                button = QPushButton()
                button.setObjectName("nav")
                button.setCheckable(True)
                button.clicked.connect(lambda checked=False, k=key: self.show_page(k))
                button.setMinimumHeight(42)
                button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                items_layout.addWidget(button)
                self.nav_buttons[key] = button
            navigation_layout.addWidget(section)
        navigation_layout.addStretch()
        side.addSpacing(12)
        separator = QFrame()
        separator.setObjectName("sidebarDivider")
        separator.setFixedHeight(1)
        side.addWidget(separator)
        side.addWidget(self.user_label)
        self.logout_button = QPushButton()
        self.logout_button.setObjectName("logout")
        self.logout_button.clicked.connect(self.logout)
        side.addWidget(self.logout_button)

        content = QVBoxLayout(); content.setContentsMargins(28, 24, 28, 24); content.setSpacing(16)
        self.page_title = QLabel(); self.page_title.setObjectName("pageTitle"); content.addWidget(self.page_title)
        self.pages = QStackedWidget(); content.addWidget(self.pages, 1)
        self.page_map = {}
        self._make_dashboard(); self._make_checkout(); self._make_cash()
        if self.is_admin():
            self._make_products(); self._make_inventory(); self._make_stocktake(); self._make_expiry(); self._make_customers(); self._make_suppliers(); self._make_purchases()
            self._make_returns(); self._make_reports(); self._make_finance(); self._make_labels(); self._make_activity(); self._make_users()
        self._make_settings()
        self.page_indices = {}
        for key in ["dashboard", "checkout", "products", "inventory", "stocktake", "expiry", "customers", "suppliers", "purchases", "cash", "returns", "reports", "finance", "labels", "activity", "users", "settings"]:
            if key in self.page_map:
                self.page_indices[key] = self.pages.count()
                self.pages.addWidget(self.page_map[key])
        wrapper = QWidget(); wrapper.setLayout(content)
        outer.addWidget(self.sidebar); outer.addWidget(wrapper, 1)
        self.setStyleSheet(STYLESHEET)

    def _new_table(self, headers):
        table = QTableWidget(0, len(headers)); table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(46)
        table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        table.horizontalHeader().setHighlightSections(False)
        table.setMinimumHeight(140)
        return table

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

    def _make_checkout(self):
        page = QWidget()
        columns = QHBoxLayout(page)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(20)
        sale_area = QWidget()
        layout = QVBoxLayout(sale_area)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        scan_row = QHBoxLayout()
        self.scan_input = QLineEdit()
        self.scan_input.setClearButtonEnabled(True)
        self.scan_input.returnPressed.connect(self.scan_barcode)
        self.scan_button = QPushButton()
        self.scan_button.setObjectName("primary")
        self.scan_button.clicked.connect(self.scan_barcode)
        scan_row.addWidget(self.scan_input, 1)
        scan_row.addWidget(self.scan_button)
        layout.addLayout(scan_row)
        tools = QHBoxLayout()
        self.hold_sale_button = QPushButton()
        self.hold_sale_button.clicked.connect(self.hold_sale)
        self.resume_sale_button = QPushButton()
        self.resume_sale_button.clicked.connect(self.resume_sale)
        receipt_lookup = QPushButton("Receipt lookup")
        receipt_lookup.clicked.connect(self.open_receipt_lookup)
        self.held_sale_status = QLabel()
        self.held_sale_status.setWordWrap(True)
        self.held_sale_status.setObjectName("fieldLabel")
        tools.addWidget(self.hold_sale_button)
        tools.addWidget(self.resume_sale_button)
        tools.addWidget(receipt_lookup)
        tools.addStretch()
        layout.addLayout(tools)
        layout.addWidget(self.held_sale_status)
        self.cart_table = self._new_table(["Photo", "Barcode", "Product", "Qty", "Unit price", "Subtotal", "Actions"])
        header = self.cart_table.horizontalHeader()
        for column in (0, 1, 3, 4, 5, 6):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        self.cart_table.setColumnWidth(0, 64)
        header.setSectionResizeMode(6, QHeaderView.Fixed)
        self.cart_table.setColumnWidth(6, 120)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        self.cart_table.verticalHeader().setDefaultSectionSize(64)
        self.cart_table.setSelectionMode(QAbstractItemView.SingleSelection)
        layout.addWidget(self.cart_table, 1)
        columns.addWidget(sale_area, 1)

        payment = QFrame()
        payment.setObjectName("paymentPanel")
        payment.setFixedWidth(286)
        summary = QVBoxLayout(payment)
        summary.setContentsMargins(18, 20, 18, 18)
        summary.setSpacing(9)
        self.payment_heading = QLabel()
        self.payment_heading.setObjectName("panelHeading")
        summary.addWidget(self.payment_heading)
        self.total_caption = QLabel()
        self.total_caption.setObjectName("fieldLabel")
        summary.addWidget(self.total_caption)
        self.total_label = QLabel("$0.00")
        self.total_label.setObjectName("checkoutTotal")
        summary.addWidget(self.total_label)
        summary.addSpacing(6)
        self.customer_label = QLabel()
        self.customer_label.setObjectName("fieldLabel")
        self.customer_combo = QComboBox()
        self.customer_combo.addItem("Walk-in customer", None)
        self.customer_combo.currentIndexChanged.connect(self.refresh_cart)
        summary.addWidget(self.customer_label)
        summary.addWidget(self.customer_combo)
        self.payment_label = QLabel()
        self.payment_label.setObjectName("fieldLabel")
        self.payment_combo = QComboBox()
        self.payment_combo.currentIndexChanged.connect(self.update_change)
        summary.addWidget(self.payment_label)
        summary.addWidget(self.payment_combo)
        coupon_row = QHBoxLayout()
        self.coupon_input = QLineEdit()
        self.coupon_input.setPlaceholderText("Coupon code")
        self.coupon_input.returnPressed.connect(self.apply_coupon)
        apply_button = QPushButton("Apply")
        apply_button.clicked.connect(self.apply_coupon)
        coupon_row.addWidget(self.coupon_input, 1)
        coupon_row.addWidget(apply_button)
        summary.addLayout(coupon_row)
        override_label = "Override selected price" if self.is_admin() else "Request price override"
        override_button = QPushButton(override_label)
        override_button.clicked.connect(self.set_price_override)
        summary.addWidget(override_button)
        self.offer_status = QLabel()
        self.offer_status.setObjectName("checkoutError")
        self.offer_status.setWordWrap(True)
        summary.addWidget(self.offer_status)
        summary.addStretch()
        self.cash_received_label = QLabel()
        self.cash_received_label.setObjectName("fieldLabel")
        self.cash_received = QDoubleSpinBox()
        self.cash_received.setRange(0, 999999999)
        self.cash_received.setDecimals(2)
        self.cash_received.setPrefix("$ ")
        self.cash_received.valueChanged.connect(self.update_change)
        summary.addWidget(self.cash_received_label)
        summary.addWidget(self.cash_received)
        self.change_label = QLabel()
        self.change_label.setObjectName("changeAmount")
        summary.addWidget(self.change_label)
        self.complete_button = QPushButton()
        self.complete_button.setObjectName("primary")
        self.complete_button.setMinimumHeight(44)
        self.complete_button.clicked.connect(self.complete_sale)
        summary.addWidget(self.complete_button)
        columns.addWidget(payment)
        self.page_map["checkout"] = page

    def _make_products(self):
        page = QWidget(); layout = QVBoxLayout(page)
        row = QHBoxLayout(); self.product_search = QLineEdit(); self.product_search.textChanged.connect(self.refresh_products)
        self.add_product_button = QPushButton(); self.add_product_button.setObjectName("primary"); self.add_product_button.clicked.connect(self.add_product)
        self.edit_product_button = QPushButton(); self.edit_product_button.setObjectName("secondary"); self.edit_product_button.clicked.connect(self.edit_product)
        self.deactivate_product_button = QPushButton(); self.deactivate_product_button.setObjectName("danger"); self.deactivate_product_button.clicked.connect(self.deactivate_product)
        row.addWidget(self.product_search, 1); row.addWidget(self.add_product_button); row.addWidget(self.edit_product_button); row.addWidget(self.deactivate_product_button)
        promotions_button = QPushButton("Manage promotions")
        promotions_button.setObjectName("secondary")
        promotions_button.clicked.connect(self.manage_promotions)
        row.addWidget(promotions_button)
        layout.addLayout(row)
        self.product_table = self._new_table(["Photo", "Barcode", "Scale PLU", "Product", "Category", "Base unit", "Cost", "Price", "Stock"])
        product_header = self.product_table.horizontalHeader()
        for column in (1, 2, 4, 5, 6, 7, 8):
            product_header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        product_header.setSectionResizeMode(0, QHeaderView.Fixed)
        product_header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.product_table.setColumnWidth(0, 64)
        self.product_table.verticalHeader().setDefaultSectionSize(56)
        self.product_table.itemDoubleClicked.connect(lambda *_: self.edit_product())
        layout.addWidget(self.product_table, 1); self.page_map["products"] = page

    def _make_inventory(self):
        page = QWidget(); layout = QVBoxLayout(page)
        row = QHBoxLayout(); self.inventory_search = QLineEdit(); self.inventory_search.textChanged.connect(self.refresh_inventory)
        self.adjust_button = QPushButton(); self.adjust_button.setObjectName("primary"); self.adjust_button.clicked.connect(self.adjust_inventory)
        row.addWidget(self.inventory_search, 1); row.addWidget(self.adjust_button); layout.addLayout(row)
        self.inventory_table = self._new_table(["Barcode", "Product", "Stock", "Price", "Updated"]); layout.addWidget(self.inventory_table, 1)
        self.page_map["inventory"] = page

    def _make_stocktake(self):
        page = QWidget(); layout = QVBoxLayout(page)
        top = QHBoxLayout()
        self.stocktake_notes = QLineEdit(); self.stocktake_notes.setPlaceholderText(self.t("stocktake_notes_ph"))
        self.stocktake_start_button = QPushButton(self.t("start_stocktake")); self.stocktake_start_button.setObjectName("primary"); self.stocktake_start_button.clicked.connect(self.start_stocktake)
        self.stocktake_refresh_button = QPushButton(self.t("refresh")); self.stocktake_refresh_button.setObjectName("secondary"); self.stocktake_refresh_button.clicked.connect(self.refresh_stocktake)
        top.addWidget(self.stocktake_notes, 1); top.addWidget(self.stocktake_start_button); top.addWidget(self.stocktake_refresh_button)
        layout.addLayout(top)
        self.stocktake_sessions_table = self._new_table(["Reference", "Status", "Created", "Created by", "Counted products", "Variance (base units)"])
        self.stocktake_sessions_table.itemSelectionChanged.connect(self.refresh_stocktake_lines)
        self.stocktake_sessions_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.stocktake_sessions_table.setMaximumHeight(190); layout.addWidget(self.stocktake_sessions_table)
        group = QGroupBox(self.t("count_instructions")); self.stocktake_count_group = group
        form = QGridLayout(group)
        self.stocktake_scan = QLineEdit(); self.stocktake_scan.setPlaceholderText(self.t("scan_product_or_carton"))
        self.stocktake_scan.returnPressed.connect(self.find_stocktake_product)
        self.stocktake_find_button = QPushButton(self.t("find_product")); self.stocktake_find_button.clicked.connect(self.find_stocktake_product)
        self.stocktake_product_label = QLabel(self.t("no_product_selected"))
        self.stocktake_manage_units_button = QPushButton(self.t("manage_package_units")); self.stocktake_manage_units_button.clicked.connect(self.manage_package_units)
        self.stocktake_unit_combo = QComboBox()
        self.stocktake_quantity = QDoubleSpinBox(); self.stocktake_quantity.setRange(0, 100000000); self.stocktake_quantity.setDecimals(3); self.stocktake_quantity.setValue(1)
        self.stocktake_add_count_button = QPushButton(self.t("add_count")); self.stocktake_add_count_button.setObjectName("primary"); self.stocktake_add_count_button.clicked.connect(lambda: self.save_stocktake_count(False))
        self.stocktake_replace_count_button = QPushButton(self.t("set_exact_total")); self.stocktake_replace_count_button.setObjectName("secondary"); self.stocktake_replace_count_button.clicked.connect(lambda: self.save_stocktake_count(True))
        form.addWidget(self.stocktake_scan, 0, 0, 1, 2); form.addWidget(self.stocktake_find_button, 0, 2)
        form.addWidget(self.stocktake_product_label, 1, 0, 1, 2); form.addWidget(self.stocktake_manage_units_button, 1, 2)
        self.stocktake_unit_label = QLabel(self.t("count_unit")); self.stocktake_quantity_label = QLabel(self.t("quantity"))
        form.addWidget(self.stocktake_unit_label, 2, 0); form.addWidget(self.stocktake_unit_combo, 2, 1)
        form.addWidget(self.stocktake_quantity_label, 2, 2); form.addWidget(self.stocktake_quantity, 2, 3)
        form.addWidget(self.stocktake_add_count_button, 3, 1); form.addWidget(self.stocktake_replace_count_button, 3, 2)
        layout.addWidget(group)
        self.stocktake_lines_table = self._new_table([self.t("product"), self.t("book_stock"), self.t("physical_count"), self.t("variance"), self.t("base_unit"), self.t("last_counted_by")])
        layout.addWidget(self.stocktake_lines_table, 1)
        actions = QHBoxLayout()
        self.stocktake_approve_button = QPushButton(self.t("approve_stocktake")); self.stocktake_approve_button.setObjectName("primary"); self.stocktake_approve_button.clicked.connect(self.approve_stocktake)
        self.stocktake_cancel_button = QPushButton(self.t("cancel_draft")); self.stocktake_cancel_button.setObjectName("danger"); self.stocktake_cancel_button.clicked.connect(self.cancel_stocktake)
        actions.addWidget(self.stocktake_approve_button); actions.addWidget(self.stocktake_cancel_button); actions.addStretch()
        layout.addLayout(actions)
        self.stocktake_product = None
        self.page_map["stocktake"] = page

    def _make_expiry(self):
        page = QWidget(); layout = QVBoxLayout(page)
        row = QHBoxLayout()
        self.expiry_window = QComboBox()
        for label, days in [("Next 7 days", 7), ("Next 30 days", 30), ("Next 60 days", 60), ("Next 90 days", 90)]:
            self.expiry_window.addItem(label, days)
        self.expiry_window.currentIndexChanged.connect(self.refresh_expiry)
        self.expiry_refresh_button = QPushButton("Refresh"); self.expiry_refresh_button.setObjectName("secondary"); self.expiry_refresh_button.clicked.connect(self.refresh_expiry)
        self.expiry_writeoff_button = QPushButton("Write off selected batch"); self.expiry_writeoff_button.setObjectName("danger"); self.expiry_writeoff_button.clicked.connect(self.writeoff_selected_batch)
        row.addWidget(self.expiry_window); row.addWidget(self.expiry_refresh_button); row.addWidget(self.expiry_writeoff_button); row.addStretch()
        layout.addLayout(row)
        self.expiry_table = self._new_table(["Product", "Barcode", "Batch", "Expiry date", "Days left", "Remaining qty"])
        layout.addWidget(self.expiry_table, 1); self.page_map["expiry"] = page

    def _make_reports(self):
        page = QWidget(); layout = QVBoxLayout(page)
        row = QHBoxLayout(); self.export_button = QPushButton(); self.export_button.setObjectName("primary"); self.export_button.clicked.connect(self.export_sales)
        z_report_button = QPushButton("End-of-day Z report")
        z_report_button.setObjectName("secondary")
        z_report_button.clicked.connect(self.open_z_report)
        receipt_lookup = QPushButton("Receipt lookup")
        receipt_lookup.setObjectName("secondary")
        receipt_lookup.clicked.connect(self.open_receipt_lookup)
        row.addWidget(z_report_button); row.addWidget(receipt_lookup); row.addStretch(); row.addWidget(self.export_button); layout.addLayout(row)
        self.report_table = self._new_table(["Sale #", "Date", "Payment", "Amount", "Cashier"]); layout.addWidget(self.report_table, 1)
        self.page_map["reports"] = page

    def _make_users(self):
        page = QWidget(); layout = QVBoxLayout(page)
        row = QHBoxLayout(); self.create_user_button = QPushButton(); self.create_user_button.setObjectName("primary"); self.create_user_button.clicked.connect(self.create_user)
        self.user_toggle_button = QPushButton(); self.user_toggle_button.setObjectName("secondary"); self.user_toggle_button.clicked.connect(self.toggle_user)
        self.reset_password_button = QPushButton(); self.reset_password_button.setObjectName("secondary"); self.reset_password_button.clicked.connect(self.reset_user_password)
        row.addWidget(self.create_user_button); row.addWidget(self.user_toggle_button); row.addWidget(self.reset_password_button); row.addStretch(); layout.addLayout(row)
        self.user_table = self._new_table(["Username", "Role", "Status", "Created"]); layout.addWidget(self.user_table, 1)
        self.page_map["users"] = page

    def _make_settings(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        panel = QWidget()
        form = QFormLayout(panel)
        form.setContentsMargins(20, 20, 20, 20)
        form.setVerticalSpacing(14)
        form.setHorizontalSpacing(24)
        scroll.setWidget(panel)
        layout.addWidget(scroll)
        self.language_label = QLabel()
        self.language_box = QComboBox()
        for label, code in [("English", "en"), ("Français", "fr"), ("العربية", "ar")]:
            self.language_box.addItem(label, code)
        self.language_box.currentIndexChanged.connect(self.change_language)
        form.addRow(self.language_label, self.language_box)
        change_password_button = QPushButton("Change my password")
        change_password_button.setObjectName("secondary")
        change_password_button.clicked.connect(self.change_own_password)
        form.addRow(change_password_button)
        self.page_map["settings"] = page
        if not self.is_admin():
            return
        self.store_name_input = QLineEdit(); self.threshold_input = QSpinBox(); self.threshold_input.setRange(0, 999999)
        self.server_url_input = QLineEdit(); self.server_url_input.setPlaceholderText("Example: http://192.168.1.10:8000")
        self.auto_backup_checkbox = QCheckBox("Enable database backups at startup and day close")
        self.scale_barcode_checkbox = QCheckBox("Enable variable-weight / scale barcodes")
        self.scale_barcode_checkbox.setToolTip("Read scale-printed EAN-13 labels using the configured local prefix/data layout.")
        self.scale_prefixes_input = QLineEdit("20=weight,21=price")
        self.scale_prefixes_input.setToolTip("EAN-13 examples: 20=weight (encoded grams), 21=price (encoded cents). Format: 20=weight,21=price")
        self.save_settings_button = QPushButton(); self.save_settings_button.setObjectName("primary"); self.save_settings_button.clicked.connect(self.save_settings)
        self.backup_button = QPushButton(); self.backup_button.setObjectName("secondary"); self.backup_button.clicked.connect(self.backup_db)
        self.restore_button = QPushButton("Restore backup"); self.restore_button.setObjectName("secondary"); self.restore_button.clicked.connect(self.restore_db)
        self.backup_status_label = QLabel()
        self.backup_status_label.setTextFormat(Qt.PlainText)
        self.backup_status_label.setWordWrap(True)
        self.verify_backup_button = QPushButton("Back up and verify now")
        self.verify_backup_button.setObjectName("secondary")
        self.verify_backup_button.clicked.connect(self.run_verified_backup)
        form.addRow("Store name", self.store_name_input); form.addRow("Low stock threshold", self.threshold_input)
        form.addRow("Central server URL (optional)", self.server_url_input)
        connection_help = QLabel("Leave blank for this PC's local database. Set the host URL on cashier PCs and restart.")
        connection_help.setWordWrap(True)
        form.addRow(connection_help)
        form.addRow(self.auto_backup_checkbox)
        form.addRow(self.backup_status_label)
        form.addRow(self.verify_backup_button)
        form.addRow(self.scale_barcode_checkbox)
        form.addRow("Scale barcode prefixes", self.scale_prefixes_input)
        scale_help = QLabel("Example local layout only: EAN-13 = 2-digit prefix + 5-digit PLU + 5-digit value + check digit. Weight value is grams; price value is cents. Your scale and local GS1 rules may use a different layout.")
        scale_help.setWordWrap(True)
        form.addRow(scale_help)
        form.addRow(self.save_settings_button); form.addRow(self.backup_button); form.addRow(self.restore_button)
        self.page_map["settings"] = page

    def change_own_password(self):
        if ChangePasswordDialog(self.current_user["username"], parent=self).exec() == ChangePasswordDialog.Accepted:
            QMessageBox.information(self, self.t("app"), "Your password was changed.")

    def _make_cash(self):
        page = QWidget(); layout = QVBoxLayout(page)
        self.cash_status = QLabel(); self.cash_status.setStyleSheet("font-size:16px;font-weight:600;background:white;padding:16px;border-radius:10px")
        layout.addWidget(self.cash_status)
        row = QHBoxLayout()
        self.open_shift_button = QPushButton("Open shift"); self.open_shift_button.setObjectName("primary"); self.open_shift_button.clicked.connect(self.open_shift)
        self.cash_in_button = QPushButton("Cash in"); self.cash_in_button.setObjectName("secondary"); self.cash_in_button.clicked.connect(lambda: self.record_cash_movement("CASH_IN"))
        self.cash_out_button = QPushButton("Cash out"); self.cash_out_button.setObjectName("secondary"); self.cash_out_button.clicked.connect(lambda: self.record_cash_movement("CASH_OUT"))
        self.close_shift_button = QPushButton("Close shift / count cash"); self.close_shift_button.setObjectName("danger"); self.close_shift_button.clicked.connect(self.close_shift)
        for b in (self.open_shift_button, self.cash_in_button, self.cash_out_button, self.close_shift_button): row.addWidget(b)
        row.addStretch(); layout.addLayout(row)
        self.shift_table = self._new_table(["Shift", "Cashier", "Opened", "Opening", "Counted", "Variance", "Status"])
        layout.addWidget(self.shift_table, 1); self.page_map["cash"] = page

    def _make_customers(self):
        page = QWidget(); layout = QVBoxLayout(page); row = QHBoxLayout()
        self.customer_search = QLineEdit(); self.customer_search.textChanged.connect(self.refresh_customers)
        self.add_customer_button = QPushButton("Add customer"); self.add_customer_button.setObjectName("primary"); self.add_customer_button.clicked.connect(self.add_customer)
        row.addWidget(self.customer_search, 1); row.addWidget(self.add_customer_button); layout.addLayout(row)
        self.customer_table = self._new_table(["Name", "Phone", "Email", "Loyalty points", "Created"]); layout.addWidget(self.customer_table, 1)
        self.page_map["customers"] = page

    def _make_suppliers(self):
        page = QWidget(); layout = QVBoxLayout(page); row = QHBoxLayout()
        self.add_supplier_button = QPushButton("Add supplier"); self.add_supplier_button.setObjectName("primary"); self.add_supplier_button.clicked.connect(self.add_supplier)
        self.supplier_purchase_button = QPushButton("Receive purchase"); self.supplier_purchase_button.setObjectName("secondary"); self.supplier_purchase_button.clicked.connect(self.receive_purchase)
        self.supplier_payment_button = QPushButton("Record supplier payment"); self.supplier_payment_button.setObjectName("secondary"); self.supplier_payment_button.clicked.connect(self.record_supplier_payment)
        row.addWidget(self.add_supplier_button); row.addWidget(self.supplier_purchase_button); row.addWidget(self.supplier_payment_button); row.addStretch(); layout.addLayout(row)
        self.supplier_table = self._new_table(["Supplier", "Contact", "Phone", "Email", "Address", "Outstanding balance"]); layout.addWidget(self.supplier_table, 1)
        self.page_map["suppliers"] = page

    def _make_purchases(self):
        page = QWidget(); layout = QVBoxLayout(page); row = QHBoxLayout()
        self.new_purchase_button = QPushButton("Receive new purchase"); self.new_purchase_button.setObjectName("primary"); self.new_purchase_button.clicked.connect(self.receive_purchase)
        row.addWidget(self.new_purchase_button); row.addStretch(); layout.addLayout(row)
        self.purchase_table = self._new_table(["Purchase #", "Date", "Supplier", "Total", "Paid", "Outstanding", "Received by"]); layout.addWidget(self.purchase_table, 1)
        self.page_map["purchases"] = page

    def _make_returns(self):
        page = QWidget(); layout = QVBoxLayout(page); row = QHBoxLayout()
        self.process_return_button = QPushButton("Process return / refund"); self.process_return_button.setObjectName("primary"); self.process_return_button.clicked.connect(lambda: self.process_return_dialog())
        row.addWidget(self.process_return_button); row.addStretch(); layout.addLayout(row)
        self.return_table = self._new_table(["Return #", "Sale #", "Date", "Cashier", "Refund", "Method", "Reason"]); layout.addWidget(self.return_table, 1)
        self.page_map["returns"] = page

    def _make_finance(self):
        page = QWidget(); layout = QVBoxLayout(page)
        date_row = QHBoxLayout(); self.finance_start = QDateEdit(QDate.currentDate().addDays(-30)); self.finance_start.setCalendarPopup(True)
        self.finance_end = QDateEdit(QDate.currentDate()); self.finance_end.setCalendarPopup(True)
        self.finance_refresh_button = QPushButton("Refresh report"); self.finance_refresh_button.setObjectName("primary"); self.finance_refresh_button.clicked.connect(self.refresh_finance)
        self.add_expense_button = QPushButton("Add expense"); self.add_expense_button.setObjectName("secondary"); self.add_expense_button.clicked.connect(self.add_expense)
        date_row.addWidget(QLabel("From")); date_row.addWidget(self.finance_start); date_row.addWidget(QLabel("To")); date_row.addWidget(self.finance_end); date_row.addWidget(self.finance_refresh_button); date_row.addWidget(self.add_expense_button); date_row.addStretch(); layout.addLayout(date_row)
        self.finance_summary_label = QLabel(); self.finance_summary_label.setWordWrap(True); self.finance_summary_label.setStyleSheet("background:white;border:1px solid #e5eaf1;border-radius:10px;padding:18px;font-size:15px")
        layout.addWidget(self.finance_summary_label)
        self.expense_table = self._new_table(["Date", "Category", "Description", "Amount", "Entered by"]); layout.addWidget(self.expense_table, 1)
        self.page_map["finance"] = page

    def _make_labels(self):
        page = QWidget(); layout = QVBoxLayout(page); row = QHBoxLayout()
        self.label_search = QLineEdit(); self.label_search.setPlaceholderText("Search products..."); self.label_search.textChanged.connect(self.refresh_labels)
        self.print_labels_button = QPushButton("Print barcode labels"); self.print_labels_button.setObjectName("primary"); self.print_labels_button.clicked.connect(self.print_barcode_labels)
        row.addWidget(self.label_search, 1); row.addWidget(self.print_labels_button); layout.addLayout(row)
        self.label_table = self._new_table(["Barcode", "Product", "Price", "Stock"]); layout.addWidget(self.label_table, 1)
        self.page_map["labels"] = page

    def _make_activity(self):
        page = QWidget(); layout = QVBoxLayout(page)
        self.activity_table = self._new_table(["Date", "User", "Action", "Details"]); layout.addWidget(self.activity_table, 1)
        self.page_map["activity"] = page

    def _translate_ui(self):
        self.setWindowTitle(self.t("app"))
        self.user_label.setText(f"{self.current_user['username']} · {self.t('admin') if self.is_admin() else self.t('cashier_role')}")
        self.language_label.setText(self.t("language"))
        self.language_box.blockSignals(True)
        self.language_box.setCurrentIndex(max(0, self.language_box.findData(self.language)))
        self.language_box.blockSignals(False)
        for group_key, (heading, _, _) in self.nav_groups.items():
            heading.setText(self.t(group_key).upper())
        for key, button in self.nav_buttons.items():
            button.setText(self.t(key).replace("&", "&&"))
            button.ensurePolished()
        label_width = max(button.fontMetrics().horizontalAdvance(button.text())
                          for button in self.nav_buttons.values())
        self.sidebar.setFixedWidth(max(265, label_width + 26 + 32 + 14))
        self.logout_button.setText(self.t("logout"))
        self.welcome.setText(self.t("welcome")); self.overview.setText(self.t("overview"))
        default_card_keys = ["today_sales", "transactions", "product_count", "low_stock"]
        for (title, _), key in zip(self.stat_cards, default_card_keys): title.setText(self.t(key))
        for group, title_key in getattr(self, "dashboard_groups", []): group.setTitle(self.t(title_key))
        self.recent_table.setHorizontalHeaderLabels([self.t("sale_id"), self.t("date"), self.t("method"), self.t("amount"), self.t("cashier")])
        self.scan_input.setPlaceholderText(self.t("scan_placeholder")); self.scan_button.setText(self.t("add_to_cart"))
        self.cart_table.setHorizontalHeaderLabels([self.t("photo_short"), self.t("barcode"), self.t("name"), self.t("quantity"), self.t("unit_price"), self.t("line_total"), self.t("remove")])
        payment_method = self.payment_combo.currentData()
        self.payment_combo.blockSignals(True)
        self.payment_combo.clear()
        for label, value in [("payment_cash", "Cash"), ("card", "Card"), ("other", "Other")]: self.payment_combo.addItem(self.t(label), value)
        if payment_method:
            self.payment_combo.setCurrentIndex(self.payment_combo.findData(payment_method))
        self.payment_combo.blockSignals(False)
        self.cash_received_label.setText(self.t("cash_received"))
        self.complete_button.setText(self.t("complete_sale"))
        self.customer_label.setText(self.t("customer"))
        self.payment_heading.setText(self.t("payment_panel_title"))
        self.payment_label.setText(self.t("method"))
        self.total_caption.setText(self.t("amount_due"))
        self.hold_sale_button.setText(self.t("hold_sale"))
        self.resume_sale_button.setText(self.t("resume_sale"))
        self.open_shift_button.setText(self.t("open_shift")); self.cash_in_button.setText(self.t("cash_in")); self.cash_out_button.setText(self.t("cash_out")); self.close_shift_button.setText(self.t("close_shift"))
        if self.is_admin():
            self.add_customer_button.setText(self.t("add_customer")); self.add_supplier_button.setText(self.t("add_supplier")); self.supplier_purchase_button.setText(self.t("receive_purchase")); self.new_purchase_button.setText(self.t("receive_purchase")); self.supplier_payment_button.setText("Record supplier payment")
            self.process_return_button.setText(self.t("process_return")); self.finance_refresh_button.setText(self.t("refresh_report")); self.add_expense_button.setText(self.t("add_expense")); self.print_labels_button.setText(self.t("print_labels"))
            self.label_search.setPlaceholderText(self.t("search"))
            self.product_search.setPlaceholderText(self.t("search")); self.add_product_button.setText(self.t("add_product")); self.edit_product_button.setText(self.t("edit_product")); self.deactivate_product_button.setText(self.t("delete_product"))
            self.product_table.setHorizontalHeaderLabels([self.t("photo_short"), self.t("barcode"), self.t("scale_plu"), self.t("name"), self.t("category"), self.t("base_unit"), self.t("cost_price"), self.t("selling_price"), self.t("stock")])
            self.inventory_search.setPlaceholderText(self.t("search")); self.adjust_button.setText(self.t("adjust_stock"))
            self.inventory_table.setHorizontalHeaderLabels([self.t("barcode"), self.t("name"), self.t("stock"), self.t("selling_price"), self.t("date")])
            self.export_button.setText(self.t("export_csv")); self.report_table.setHorizontalHeaderLabels([self.t("sale_id"), self.t("date"), self.t("method"), self.t("amount"), self.t("cashier")])
            self.create_user_button.setText(self.t("create_user")); self.user_toggle_button.setText(self.t("enable") + " / " + self.t("disable")); self.reset_password_button.setText(self.t("reset_password"))
            if hasattr(self, "expiry_table"):
                self.expiry_refresh_button.setText("Refresh"); self.expiry_writeoff_button.setText("Write off selected batch")
                self.expiry_table.setHorizontalHeaderLabels(["Product", "Barcode", "Batch", "Expiry date", "Days left", "Remaining qty"])
            if hasattr(self, "stocktake_start_button"):
                self.stocktake_notes.setPlaceholderText(self.t("stocktake_notes_ph")); self.stocktake_start_button.setText(self.t("start_stocktake"))
                self.stocktake_refresh_button.setText(self.t("refresh")); self.stocktake_count_group.setTitle(self.t("count_instructions"))
                self.stocktake_scan.setPlaceholderText(self.t("scan_product_or_carton")); self.stocktake_find_button.setText(self.t("find_product"))
                self.stocktake_manage_units_button.setText(self.t("manage_package_units")); self.stocktake_unit_label.setText(self.t("count_unit"))
                self.stocktake_quantity_label.setText(self.t("quantity")); self.stocktake_add_count_button.setText(self.t("add_count"))
                self.stocktake_replace_count_button.setText(self.t("set_exact_total")); self.stocktake_approve_button.setText(self.t("approve_stocktake"))
                self.stocktake_cancel_button.setText(self.t("cancel_draft")); self.stocktake_sessions_table.setHorizontalHeaderLabels(["Reference", "Status", "Created", "Created by", "Counted products", "Variance (base units)"])
                self.stocktake_lines_table.setHorizontalHeaderLabels([self.t("product"), self.t("book_stock"), self.t("physical_count"), self.t("variance"), self.t("base_unit"), self.t("last_counted_by")])
            if self.is_admin():
                self.dashboard_low_table.setHorizontalHeaderLabels(["Product", "Barcode", "Stock"])
                self.dashboard_expiry_table.setHorizontalHeaderLabels(["Product", "Batch", "Expiry", "Qty", "Days"])
                self.dashboard_top_table.setHorizontalHeaderLabels(["Product", "Qty sold", "Revenue"])
                self.dashboard_daily_table.setHorizontalHeaderLabels(["Date", "Sales"])
            self.store_name_input.setText(db.get_setting("store_name", "Retail POS")); self.threshold_input.setValue(int(db.get_setting("low_stock_threshold", "5")))
            self.server_url_input.setText(network.get_server_url())
            self.auto_backup_checkbox.setChecked(db.get_setting("auto_backup_enabled", "1") == "1")
            self.scale_barcode_checkbox.setChecked(db.get_setting("scale_barcode_enabled", "1") == "1")
            self.scale_prefixes_input.setText(db.get_setting("scale_barcode_prefixes", "20=weight,21=price"))
            self.save_settings_button.setText(self.t("save_settings")); self.backup_button.setText(self.t("backup")); self.restore_button.setText("Restore backup")
            self.refresh_backup_status()
        if self.language == "ar":
            self.setLayoutDirection(Qt.RightToLeft)
        else:
            self.setLayoutDirection(Qt.LeftToRight)
        for key, index in getattr(self, "page_indices", {}).items():
            if self.pages.currentIndex() == index:
                self.page_title.setText(self.t(key))
                for nav_key, button in self.nav_buttons.items():
                    button.setChecked(nav_key == key)
                break
        self.update_change()

    def change_language(self, index):
        code = self.language_box.itemData(index)
        if code and code != self.language:
            try:
                db.set_setting("language", code)
            except Exception as exc:
                self.language_box.blockSignals(True)
                self.language_box.setCurrentIndex(self.language_box.findData(self.language))
                self.language_box.blockSignals(False)
                QMessageBox.warning(self, self.t("app"), str(exc))
                return
            self.language = code
            self._translate_ui()
            self.refresh_all()

    def show_page(self, key):
        if key not in self.page_map or (not self.is_admin() and key not in ("dashboard", "checkout", "cash", "settings")):
            QMessageBox.warning(self, self.t("app"), self.t("admin_only")); return
        index = self.page_indices[key]
        self.pages.setCurrentIndex(index); self.page_title.setText(self.t(key))
        for nav_key, button in self.nav_buttons.items():
            button.setChecked(nav_key == key)
        for heading, _, keys in self.nav_groups.values():
            if key in keys:
                heading.setChecked(True)
                break
        self.navigation_scroll.ensureWidgetVisible(self.nav_buttons[key])
        if key == "checkout":
            self.refresh_cart()
            self.scan_input.setFocus()
        if key == "products": self.refresh_products()
        elif key == "inventory": self.refresh_inventory()
        elif key == "stocktake": self.refresh_stocktake()
        elif key == "expiry": self.refresh_expiry()
        elif key == "reports": self.refresh_reports()
        elif key == "users": self.refresh_users()
        elif key == "cash": self.refresh_cash()
        elif key == "customers": self.refresh_customers()
        elif key == "suppliers": self.refresh_suppliers()
        elif key == "purchases": self.refresh_purchases()
        elif key == "returns": self.refresh_returns()
        elif key == "finance": self.refresh_finance()
        elif key == "labels": self.refresh_labels()
        elif key == "activity": self.refresh_activity()
        elif key == "settings" and self.is_admin(): self.refresh_backup_status()

    def logout(self):
        self.close()
        # Main entry can be restarted to switch user; no user state is retained in a file.

    def refresh_all(self):
        self.refresh_dashboard(); self.refresh_cart(); self.refresh_customer_selector()
        if self.is_admin():
            self.refresh_products(); self.refresh_inventory(); self.refresh_stocktake(); self.refresh_expiry(); self.refresh_reports(); self.refresh_users()
            self.refresh_customers(); self.refresh_suppliers(); self.refresh_purchases(); self.refresh_returns(); self.refresh_finance(); self.refresh_labels(); self.refresh_activity()
        self.refresh_cash()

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
            today, transactions, products, low, recent = db.dashboard_data(threshold)
            values = [money(today), str(transactions), str(products), str(low)]
            for (_, value), val in zip(self.stat_cards, values): value.setText(val)
            self._fill_table(self.recent_table, recent, lambda r: [f"#{r['id']}", r["created_at"], r["payment_method"], money(r["total"]), r["cashier"]])

    def refresh_expiry(self):
        if not self.is_admin() or not hasattr(self, "expiry_table"):
            return
        days = int(self.expiry_window.currentData() or 30)
        rows = db.list_product_batches(days)
        self.expiry_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            values = [row["product_name"], row["barcode"] or "—", row["batch_number"], row["expiry_date"],
                      ("EXPIRED" if int(row["days_left"]) < 0 else str(row["days_left"])), f"{row['quantity_remaining']:g}"]
            for j, value in enumerate(values): self.expiry_table.setItem(i, j, QTableWidgetItem(str(value)))
            self.expiry_table.item(i, 0).setData(Qt.UserRole, int(row["id"]))

    def writeoff_selected_batch(self):
        if not self.require_admin(): return
        row = self.expiry_table.currentRow()
        if row < 0:
            QMessageBox.information(self, self.t("app"), "Select a batch first."); return
        batch_id = self.expiry_table.item(row, 0).data(Qt.UserRole)
        available = float(self.expiry_table.item(row, 5).text())
        quantity, ok = QInputDialog.getDouble(self, "Write off batch", f"Quantity to remove (available {available:g})", available, 0.001, available, 3)
        if not ok: return
        reason, ok = QInputDialog.getText(self, "Write off batch", "Reason (expired / damaged / recalled)")
        if not ok or not reason.strip(): return
        try: db.writeoff_batch(batch_id, quantity, reason.strip(), self.current_user["username"])
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_expiry(); self.refresh_dashboard(); self.refresh_inventory()

    def _fill_table(self, table, rows, formatter):
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, value in enumerate(formatter(row)):
                table.setItem(i, j, QTableWidgetItem(str(value)))

    def _set_product_id(self, item, product_id):
        item.setData(Qt.UserRole, int(product_id))

    def _selected_id(self, table):
        row = table.currentRow()
        if row < 0: return None
        item = table.item(row, 0)
        if item is None: return None
        return item.data(Qt.UserRole)

    def refresh_products(self):
        if not self.is_admin(): return
        rows = db.search_products(self.product_search.text().strip(), active_only=False)
        self.product_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            photo_item = QTableWidgetItem()
            photo = absolute_image_path(row["image_path"])
            if photo: photo_item.setIcon(QIcon(QPixmap(str(photo)).scaled(56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
            else: photo_item.setText("—")
            self._set_product_id(photo_item, row["id"]); self.product_table.setItem(i, 0, photo_item)
            values = [row["barcode"] or "", row["scale_code"] or "", row["name"], row["category"], row.get("base_unit", "piece") if isinstance(row, dict) else (row["base_unit"] or "piece"), money(row["cost_price"]), money(row["price"]), f"{row['stock']:g}" + (" · inactive" if not row["active"] else "")]
            for j, value in enumerate(values, 1): self.product_table.setItem(i, j, QTableWidgetItem(str(value)))

    def _product_dialog(self, product=None):
        dialog = ProductDialog(self.t, product, self)
        if dialog.exec() != QDialog.Accepted: return
        values = dialog.values()
        if not values["name"]:
            QMessageBox.warning(self, self.t("app"), "Product name is required."); return
        try:
            old_image = product["image_path"] if product else None
            source = values.pop("photo_source")
            if source:
                old_abs = absolute_image_path(old_image)
                if not old_abs or Path(source).resolve() != old_abs.resolve():
                    image_path = save_product_image(source)
                else:
                    image_path = old_image
            else:
                image_path = None
            product_id = product["id"] if product else None
            db.save_product(product_id, values["barcode"], values["name"], values["category"], values["cost_price"], values["price"], values["stock"], image_path, self.current_user["username"], values["scale_code"], values["base_unit"])
            if old_image and old_image != image_path:
                remove_product_image(old_image)
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_all()

    def add_product(self):
        if self.require_admin(): self._product_dialog()

    def edit_product(self):
        if not self.require_admin(): return
        product_id = self._selected_id(self.product_table)
        product = db.get_product(product_id) if product_id else None
        if not product:
            QMessageBox.information(self, self.t("app"), self.t("select_product")); return
        self._product_dialog(product)

    def deactivate_product(self):
        if not self.require_admin(): return
        product_id = self._selected_id(self.product_table)
        if not product_id:
            QMessageBox.information(self, self.t("app"), self.t("select_product")); return
        if QMessageBox.question(self, self.t("app"), self.t("confirm_deactivate")) != QMessageBox.Yes: return
        db.delete_product(product_id); self.refresh_all()

    def manage_promotions(self):
        if not self.require_admin():
            return
        product_id = self._selected_id(self.product_table)
        if product_id is None:
            QMessageBox.information(self, self.t("app"), self.t("select_product"))
            return
        product = db.get_product(product_id)
        if not product:
            return
        try:
            offers = [offer for offer in db.list_promotions() if offer["product_id"] == product_id]
            labels = [f"#{o['id']} {o['name']} ({o['starts_on']} to {o['ends_on']})" for o in offers]
            selected, ok = QInputDialog.getItem(self, "Promotions", product["name"],
                                                ["Create promotion", *labels], 0, False)
            if not ok:
                return
            offer = offers[labels.index(selected)] if selected in labels else None
            if offer:
                action, ok = QInputDialog.getItem(self, "Manage promotion", selected,
                                                  ["Edit", "Deactivate"], 0, False)
                if not ok:
                    return
                if action == "Deactivate":
                    if QMessageBox.question(self, "Promotions", f"Deactivate {offer['name']}?") == QMessageBox.Yes:
                        db.deactivate_promotion(offer["id"], self.current_user["username"])
                        self.refresh_cart()
                    return
            dialog = PromotionDialog(product, offer, self)
            while dialog.exec() == QDialog.Accepted:
                try:
                    db.save_promotion(dialog.offer(), self.current_user["username"], offer["id"] if offer else None)
                except Exception as exc:
                    QMessageBox.warning(self, "Promotions", str(exc))
                else:
                    self.refresh_cart()
                    return
        except Exception as exc:
            QMessageBox.warning(self, "Promotions", str(exc))

    def apply_coupon(self):
        self.applied_coupon = self.coupon_input.text().strip()
        self.refresh_cart()
        self.scan_input.setFocus()

    def set_price_override(self):
        index = self.cart_table.currentRow()
        if not 0 <= index < len(self.cart):
            QMessageBox.information(self, "Price override", "Select a cart line first.")
            return
        item = self.cart[index]
        value, ok = QInputDialog.getDouble(self, "Price override",
                                          "Unit price in USD (-1 removes the override)",
                                          item.get("override_price", item["price"]), -1, 999999999, 2)
        if not ok:
            return
        if value == -1:
            self.clear_price_override(item)
        elif value < 0:
            QMessageBox.warning(self, "Price override", "Enter -1 or a nonnegative unit price.")
            return
        elif self.is_admin():
            item["override_price"] = value
        else:
            token = self.request_price_approval(item, value)
            if token is None:
                return
            item["override_price"] = value
            item["override_approval"] = token
        self.refresh_cart()

    def request_price_approval(self, item, price):
        summary = (
            f"Cashier: {self.current_user['username']}\n{item['qty']:g} × {item['name']}\n"
            f"Regular unit price: {money(item['price'])}\nProposed unit price: {money(price)}"
        )
        dialog = SupervisorApprovalDialog(summary, "Approve price", self, request_reason=True)
        while dialog.exec() == QDialog.Accepted:
            try:
                return db.approve_price_override(self.current_user["username"], item["product_id"], item["qty"],
                                                 price, dialog.reason.text(), dialog.username.text(), dialog.password.text(),
                                                 regular_price=item["price"])
            except Exception as exc:
                dialog.password.clear()
                QMessageBox.warning(self, "Supervisor approval", str(exc))
        return None

    @staticmethod
    def clear_price_override(item):
        item.pop("override_price", None)
        item.pop("override_approval", None)


    def scan_barcode(self):
        code = self.scan_input.text().strip()
        if not code:
            return
        product = db.find_product_by_barcode(code)
        quantity = float(product.get("scan_factor", 1.0)) if product else 1.0
        package_unit = str(product.get("scan_unit_name", "") or "") if product and quantity != 1.0 else ""
        display_barcode = code
        measured_unit = ""
        if product is None and db.get_setting("scale_barcode_enabled", "1") == "1":
            try:
                decoded = decode_scale_barcode(code, db.get_setting("scale_barcode_prefixes", "20=weight,21=price"))
            except ValueError as exc:
                self.scan_input.clear()
                QMessageBox.warning(self, self.t("app"), str(exc))
                self.scan_input.setFocus()
                return
            if decoded:
                product = db.find_product_by_scale_code(decoded["plu"])
                if product:
                    measured_unit = "kg"
                    if decoded["kind"] == "weight":
                        quantity = float(decoded["quantity"])
                    else:
                        unit_price = float(product["price"])
                        if unit_price <= 0:
                            QMessageBox.warning(self, self.t("app"), "This scale-priced product needs a selling price per kg greater than zero.")
                            self.scan_input.clear(); self.scan_input.setFocus(); return
                        quantity = float(decoded["amount"]) / unit_price
                    display_barcode = f"{code} · scale"
        self.scan_input.clear()
        if not product:
            QMessageBox.warning(self, self.t("app"), self.t("product_not_found")); self.scan_input.setFocus(); return
        if float(product["stock"]) <= 0:
            QMessageBox.warning(self, self.t("app"), self.t("no_stock")); self.scan_input.setFocus(); return
        existing = next((item for item in self.cart if item["product_id"] == product["id"] and item.get("unit", "") == measured_unit), None)
        new_total_qty = (existing["qty"] if existing else 0.0) + quantity
        if new_total_qty > float(product["stock"]) + 1e-9:
            QMessageBox.warning(self, self.t("app"), self.t("no_stock")); self.scan_input.setFocus(); return
        if existing:
            if existing.get("override_approval"):
                self.clear_price_override(existing)
            existing["qty"] = new_total_qty
            if measured_unit:
                existing["unit"] = measured_unit
                existing["barcode"] = display_barcode
        else:
            self.cart.append({"product_id": product["id"], "barcode": display_barcode, "name": product["name"],
                              "qty": quantity, "price": product["price"], "stock": product["stock"],
                              "unit": measured_unit, "base_unit": product.get("base_unit", "piece"),
                              "package_unit": package_unit, "image_path": product["image_path"]})
        self.refresh_cart(); self.scan_input.setFocus()

    def refresh_cart(self):
        if not hasattr(self, "cart_table"): return
        self.checkout_quote = None
        self.hold_sale_button.setEnabled(bool(self.cart))
        self.held_sale_status.setText(
            f"{self.t('held_sale')} · {self.current_held_note or self.current_held_id[:8]}"
            if self.current_held_id else ""
        )
        self.held_sale_status.setVisible(bool(self.current_held_id))
        self.offer_status.clear()
        if self.cart:
            try:
                self.checkout_quote = db.quote_sale(self.cart, self.current_user["username"],
                                                   self.customer_combo.currentData(), self.applied_coupon)
            except Exception as exc:
                self.offer_status.setText(str(exc))
            else:
                if self.applied_coupon:
                    self.offer_status.setText(f"Coupon accepted: {self.applied_coupon}")
        self.complete_button.setEnabled(bool(self.cart) and self.checkout_quote is not None)
        quoted_lines = self.checkout_quote["lines"] if self.checkout_quote else []
        self.cart_table.setRowCount(len(self.cart))
        for i, item in enumerate(self.cart):
            pix = QPixmap(str(absolute_image_path(item.get("image_path")) or ""))
            photo_item = QTableWidgetItem()
            if not pix.isNull(): photo_item.setIcon(QIcon(pix.scaled(48, 48, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
            self.cart_table.setItem(i, 0, photo_item)
            qty_text = f"{item['qty']:.3f} kg" if item.get("unit") == "kg" else f"{item['qty']:g} {item.get('base_unit', 'piece')}"
            quoted = quoted_lines[i] if quoted_lines else None
            adjustment = quoted["adjustment"] if quoted else ""
            name = f"{item['name']} · {adjustment}" if adjustment else item["name"]
            values = [item["barcode"], name, qty_text, money(item.get("override_price", item["price"])),
                      money(quoted["line_total"]) if quoted else "—"]
            for j, value in enumerate(values, 1): self.cart_table.setItem(i, j, QTableWidgetItem(str(value)))
            if self.cart_table.cellWidget(i, 6) is None:
                controls = QWidget()
                row = QHBoxLayout(controls)
                row.setContentsMargins(4, 4, 4, 4)
                row.setSpacing(4)
                minus = QPushButton("−")
                plus = QPushButton("+")
                remove = QPushButton("×")
                for button in (minus, plus, remove):
                    button.setFixedSize(30, 34)
                    button.setStyleSheet("padding:0; min-height:0;")
                minus.setAccessibleName(self.t("decrease"))
                plus.setAccessibleName(self.t("increase"))
                remove.setAccessibleName(self.t("remove"))
                minus.clicked.connect(lambda checked=False, idx=i: self.change_cart_qty(idx, -1))
                plus.clicked.connect(lambda checked=False, idx=i: self.change_cart_qty(idx, 1))
                remove.clicked.connect(lambda checked=False, idx=i: self.remove_cart_item(idx))
                row.addWidget(minus)
                row.addWidget(plus)
                row.addWidget(remove)
                self.cart_table.setCellWidget(i, 6, controls)
        total = self.checkout_quote["total"] if self.checkout_quote else 0
        self.total_label.setText("—" if self.cart and not self.checkout_quote else money(total)); self.update_change()

    def change_cart_qty(self, index, delta):
        if index >= len(self.cart): return
        item = self.cart[index]
        step = 0.05 if item.get("unit") == "kg" or item.get("base_unit") == "kg" else 1.0
        old_qty = item["qty"]
        item["qty"] += step * delta
        if item["qty"] <= 0: self.cart.pop(index)
        elif item["qty"] > item["stock"]:
            item["qty"] = item["stock"]; QMessageBox.warning(self, self.t("app"), self.t("no_stock"))
        if item.get("override_approval") and item["qty"] != old_qty:
            self.clear_price_override(item)
        self.refresh_cart()

    def remove_cart_item(self, index):
        if index < len(self.cart): self.cart.pop(index); self.refresh_cart()

    def update_change(self):
        if not hasattr(self, "change_label"): return
        total = self.checkout_quote["total"] if self.checkout_quote else 0
        if self.payment_combo.currentData() == "Cash":
            self.cash_received.setEnabled(True)
            change = max(0, self.cash_received.value() - total) if self.checkout_quote else 0
            self.change_label.setText(f"{self.t('change')}: {money(change)}")
        else:
            self.cash_received.setEnabled(False); self.change_label.setText(f"{self.t('change')}: $0.00")

    def hold_sale(self):
        if not self.cart:
            QMessageBox.information(self, self.t("hold_sale"), self.t("empty_cart"))
            return
        note, ok = QInputDialog.getText(self, self.t("hold_sale"), self.t("hold_reference"),
                                       text=self.current_held_note)
        if not ok:
            return
        hold_id = self.current_held_id or self.hold_request_id or uuid.uuid4().hex
        self.hold_request_id = hold_id
        try:
            db.save_held_sale(hold_id, self.cart, self.current_user["username"],
                              self.customer_combo.currentData(), self.applied_coupon, note,
                              self.current_held_revision)
        except Exception as exc:
            QMessageBox.warning(self, self.t("hold_sale"), str(exc))
            return
        self.clear_checkout()
        self.refresh_all()
        self.scan_input.setFocus()

    def resume_sale(self):
        if self.cart:
            QMessageBox.information(self, self.t("resume_sale"), self.t("hold_current_first"))
            return
        try:
            rows = db.list_held_sales(self.current_user["username"])
            if not rows:
                QMessageBox.information(self, self.t("resume_sale"), self.t("no_held_sales"))
                return
            labels = [f"{row['id'][:8]} · {row['note'] or self.t('held_sale')} · "
                      f"{row['line_count']} · {row['updated_at']} UTC" for row in rows]
            choice, ok = QInputDialog.getItem(self, self.t("resume_sale"), self.t("choose_held_sale"),
                                             labels, 0, False)
            if not ok:
                return
            restored = db.resume_held_sale(rows[labels.index(choice)]["id"], self.current_user["username"])
            self.refresh_customer_selector()
            customer_index = self.customer_combo.findData(restored["customer_id"])
            if customer_index < 0:
                raise ValueError(self.t("held_customer_missing"))
        except Exception as exc:
            QMessageBox.warning(self, self.t("resume_sale"), str(exc))
            return
        self.cart = restored["cart"]
        self.current_held_id = restored["id"]
        self.current_held_revision = restored["revision"]
        self.current_held_note = restored["note"]
        self.hold_request_id = None
        self.applied_coupon = restored["coupon"]
        self.coupon_input.setText(self.applied_coupon)
        self.customer_combo.setCurrentIndex(customer_index)
        self.cash_received.setValue(0)
        self.payment_combo.setCurrentIndex(self.payment_combo.findData("Cash"))
        self.refresh_cart()
        self.scan_input.setFocus()

    def clear_checkout(self):
        self.cart.clear()
        self.current_held_id = None
        self.current_held_revision = 0
        self.current_held_note = ""
        self.hold_request_id = None
        self.applied_coupon = ""
        self.coupon_input.clear()
        self.cash_received.setValue(0)
        self.customer_combo.setCurrentIndex(0)


    def complete_sale(self):
        if not self.cart:
            QMessageBox.information(self, self.t("app"), self.t("empty_cart")); return
        if not self.checkout_quote:
            self.refresh_cart()
            return
        method = self.payment_combo.currentData() or "Cash"
        total = self.checkout_quote["total"] if self.checkout_quote else 0
        tendered = self.cash_received.value() if method == "Cash" else total
        if method == "Cash" and tendered + 1e-9 < total:
            QMessageBox.warning(self, self.t("app"), self.t("insufficient_cash")); return
        cart_copy = [dict(x) for x in self.cart]
        try:
            customer_id = self.customer_combo.currentData()
            quoted_lines = self.checkout_quote["lines"]
            expected_lines = [line["line_total"] for line in quoted_lines]
            sale_id, total, change = db.create_sale(cart_copy, method, self.current_user["username"], tendered,
                                                   customer_id, self.applied_coupon, expected_lines, require_shift=True,
                                                   held_sale_id=self.current_held_id, held_revision=self.current_held_revision)
        except Exception as exc:
            self.refresh_cart()
            QMessageBox.warning(self, self.t("app"), str(exc))
            return
        receipt_items = [{**item, **quote} for item, quote in zip(cart_copy, quoted_lines)]
        receipt = self.build_receipt(sale_id, receipt_items, total, method, tendered, change)
        self.clear_checkout()
        self.refresh_all()
        ReceiptDialog(receipt, self.t, self).exec()
        self.scan_input.setFocus()

    def build_receipt(self, sale_id, items, total, method, tendered, change):
        sale = {
            "id": sale_id, "receipt_store": db.get_setting("store_name", "Retail POS"),
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "cashier": self.current_user["username"], "payment_method": method,
            "total": total, "amount_tendered": tendered, "change_due": change,
        }
        receipt_items = [{
            "product_name": item["name"], "quantity": item["qty"],
            "receipt_unit": item.get("receipt_unit", item.get("unit") or item.get("base_unit", "")),
            "unit_price": item["price"], "line_total": item["line_total"],
            "price_adjustment": item["adjustment"],
        } for item in items]
        return format_receipt(sale, receipt_items, self.t("receipt_title"), self.t("thank_you"))

    def open_receipt_lookup(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Receipt lookup")
        dialog.resize(860, 660)
        layout = QVBoxLayout(dialog)
        filters = QHBoxLayout()
        number = QLineEdit()
        number.setPlaceholderText("Receipt number")
        number.setAccessibleName("Receipt number")
        use_date = QCheckBox("On date")
        day = QDateEdit(QDate.currentDate())
        day.setCalendarPopup(True)
        day.setDisplayFormat("yyyy-MM-dd")
        day.setEnabled(False)
        use_date.toggled.connect(day.setEnabled)
        cashier = QLineEdit()
        cashier.setPlaceholderText("Cashier username")
        cashier.setAccessibleName("Cashier username")
        payment = QComboBox()
        payment.setAccessibleName("Payment method")
        payment.addItem("All payments", "")
        for method in ("Cash", "Card", "Other"):
            payment.addItem(method, method)
        search = QPushButton("Search")
        search.setObjectName("primary")
        for field in (number, use_date, day):
            filters.addWidget(field)
        if self.is_admin():
            filters.addWidget(cashier)
        else:
            cashier.hide()
        filters.addWidget(payment)
        filters.addWidget(search)
        layout.addLayout(filters)

        results = self._new_table(["Receipt", "Date / time", "Cashier", "Payment", "Total"])
        results.setSelectionMode(QAbstractItemView.SingleSelection)
        layout.addWidget(results, 1)
        status = QLabel()
        status.setWordWrap(True)
        layout.addWidget(status)
        items_table = self._new_table(["Item", "Sold", "Returned", "Line paid", "Adjustment"])
        layout.addWidget(items_table, 1)

        actions = QHBoxLayout()
        more = QPushButton("Load more")
        duplicate = QPushButton("Print duplicate")
        return_button = QPushButton("Process return" if self.is_admin() else "Request refund")
        close_button = QPushButton(self.t("close"))
        actions.addWidget(more)
        actions.addStretch()
        actions.addWidget(duplicate)
        actions.addWidget(return_button)
        actions.addWidget(close_button)
        layout.addLayout(actions)

        scope = None if self.is_admin() else self.current_user["username"]
        active_filters = {}
        cursor = None
        selected_sale = None
        selected_items = []

        def load_detail():
            nonlocal selected_sale, selected_items
            selected_sale, selected_items = None, []
            duplicate.setEnabled(False)
            return_button.setEnabled(False)
            items_table.setRowCount(0)
            selected_rows = results.selectionModel().selectedRows()
            if not selected_rows:
                return
            sale_id = results.item(selected_rows[0].row(), 0).data(Qt.UserRole)
            try:
                sale, items = db.sale_detail(sale_id, cashier_scope=scope)
                if sale is None:
                    raise ValueError("Receipt is unavailable.")
            except Exception as exc:
                status.setText(str(exc))
                return
            selected_sale, selected_items = sale, items
            self._fill_table(items_table, items, lambda item: [
                item["product_name"], f"{item['quantity']:g}", f"{item['returned_qty']:g}",
                money(item["line_total"]), item["price_adjustment"],
            ])
            duplicate.setEnabled(True)
            return_button.setEnabled(any(item["quantity"] - item["returned_qty"] > 1e-9 for item in items))

        def load_page(append=False):
            nonlocal active_filters, cursor
            if not append:
                raw = number.text().strip().removeprefix("#")
                if raw and (not raw.isascii() or not raw.isdecimal() or len(raw) > 19 or
                            not 0 < int(raw) <= 9223372036854775807):
                    status.setText("Enter a positive receipt number.")
                    return
                active_filters = {
                    "sale_id": int(raw) if raw else None,
                    "business_date": day.date().toString(Qt.ISODate) if use_date.isChecked() else "",
                    "cashier": cashier.text().strip(),
                    "payment_method": payment.currentData(),
                }
                results.setRowCount(0)
                load_detail()
                cursor = None
            try:
                page = db.search_receipts(**active_filters, before_id=cursor, cashier_scope=scope)
            except Exception as exc:
                status.setText(str(exc))
                more.setEnabled(append and cursor is not None)
                return
            first = results.rowCount()
            rows = page["rows"]
            results.setRowCount(first + len(rows))
            for index, row in enumerate(rows, first):
                values = (f"#{row['id']}", row["local_time"] or row["created_at"],
                          row["cashier"], row["payment_method"], money(row["total"]))
                for column, value in enumerate(values):
                    cell = QTableWidgetItem(str(value))
                    if column == 0:
                        cell.setData(Qt.UserRole, row["id"])
                    results.setItem(index, column, cell)
            cursor = page["next_before"]
            more.setEnabled(cursor is not None)
            status.setText(f"{results.rowCount()} receipts shown" if results.rowCount() else "No receipts found.")
            if not append and rows:
                results.selectRow(0)

        def print_duplicate():
            if selected_sale is None:
                return
            text = format_receipt(selected_sale, selected_items, self.t("receipt_title"),
                                  self.t("thank_you"), duplicate=True)
            receipt = ReceiptDialog(text, self.t, dialog)
            receipt.setWindowTitle(f"Duplicate receipt #{selected_sale['id']}")
            receipt.exec()

        def return_selected():
            if selected_sale is None:
                return
            self.process_return_dialog(selected_sale["id"], parent=dialog)
            load_detail()

        results.itemSelectionChanged.connect(load_detail)
        search.clicked.connect(lambda: load_page())
        number.returnPressed.connect(lambda: load_page())
        cashier.returnPressed.connect(lambda: load_page())
        more.clicked.connect(lambda: load_page(append=True))
        duplicate.clicked.connect(print_duplicate)
        return_button.clicked.connect(return_selected)
        close_button.clicked.connect(dialog.accept)
        load_page()
        dialog.exec()


    def refresh_inventory(self):
        if not self.is_admin(): return
        rows = db.list_inventory(self.inventory_search.text().strip())
        self.inventory_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            values = [row["barcode"] or "", row["name"], f"{row['stock']:g}", money(row["price"]), row["updated_at"] or ""]
            for j, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if j == 0: item.setData(Qt.UserRole, row["id"])
                self.inventory_table.setItem(i, j, item)

    def adjust_inventory(self):
        if not self.require_admin(): return
        row = self.inventory_table.currentRow()
        if row < 0: QMessageBox.information(self, self.t("app"), self.t("select_product")); return
        product_id = self.inventory_table.item(row, 0).data(Qt.UserRole)
        product = db.get_product(product_id) if product_id else None
        qty, ok = QInputDialog.getDouble(self, self.t("adjust_stock"), self.t("adjustment_qty"), 0, -999999, 999999, 3)
        if not ok or qty == 0: return
        note, ok = QInputDialog.getText(self, self.t("adjust_stock"), self.t("note"))
        if not ok: return
        try: db.adjust_stock(product["id"], qty, note, self.current_user["username"])
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        QMessageBox.information(self, self.t("app"), self.t("stock_updated")); self.refresh_all()

    def open_z_report(self):
        if not self.require_admin():
            return
        try:
            initial = db.get_z_report()
        except Exception as exc:
            QMessageBox.warning(self, "Z report", str(exc))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("End-of-day Z report")
        dialog.resize(700, 620)
        layout = QVBoxLayout(dialog)
        date_row = QHBoxLayout()
        day = QDateEdit(QDate.fromString(initial["business_date"], Qt.ISODate))
        day.setCalendarPopup(True)
        day.setDisplayFormat("yyyy-MM-dd")
        day.setMaximumDate(day.date())
        date_row.addWidget(QLabel("Business date"))
        date_row.addWidget(day)
        date_row.addStretch()
        layout.addLayout(date_row)
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        layout.addWidget(preview, 1)
        backup_result = QLabel()
        backup_result.setTextFormat(Qt.PlainText)
        backup_result.setWordWrap(True)
        layout.addWidget(backup_result)
        actions = QHBoxLayout()
        finalize = QPushButton("Close business day")
        finalize.setObjectName("primary")
        print_button = QPushButton("Print saved report")
        close_button = QPushButton(self.t("close"))
        for button in (finalize, print_button, close_button):
            actions.addWidget(button)
        layout.addLayout(actions)
        report = initial

        def render():
            preview.setPlainText(self.format_z_report(report))
            finalize.setEnabled(report["id"] is None and not report["open_shifts"])
            print_button.setEnabled(report["id"] is not None)
            if report["id"] is not None:
                backup_result.setText(self.backup_status_text())

        def reload_report():
            nonlocal report
            try:
                report = db.get_z_report(day.date().toString(Qt.ISODate))
            except Exception as exc:
                preview.setPlainText(str(exc))
                finalize.setEnabled(False)
                print_button.setEnabled(False)
                return
            render()

        def finalize_report():
            nonlocal report
            selected = report["business_date"]
            message = f"Finalize the store-wide Z report for {selected}?"
            if report["is_current_day"]:
                message += "\n\nSales, refunds, and register activity will resume on the next local calendar day."
            if QMessageBox.question(dialog, "Close business day", message) != QMessageBox.Yes:
                return
            try:
                report = db.close_business_day(selected, self.current_user["username"])
            except Exception as exc:
                QMessageBox.warning(dialog, "Z report", str(exc))
                reload_report()
                return
            render()

        def print_report():
            receipt = ReceiptDialog(preview.toPlainText(), self.t, dialog)
            receipt.setWindowTitle("Print Z report")
            receipt.print_button.setText("Print report")
            receipt.resize(700, 620)
            receipt.exec()

        refresh_button = QPushButton("Refresh")
        date_row.addWidget(refresh_button)
        refresh_button.clicked.connect(reload_report)
        day.dateChanged.connect(reload_report)
        finalize.clicked.connect(finalize_report)
        print_button.clicked.connect(print_report)
        close_button.clicked.connect(dialog.accept)
        render()
        dialog.exec()

    @staticmethod
    def format_z_report(report):
        lines = [report["store"],
                 f"Z REPORT #{report['id']}" if report["id"] is not None else "END-OF-DAY PREVIEW",
                 f"Business date {report['business_date']}"]
        if report["id"] is not None:
            lines.append(f"Closed by {report['closed_by']} at {report['closed_at']} UTC")
        lines.extend(["", f"Gross sales ({report['sale_count']} sales)  {money(report['gross_sales'])}",
                      f"Refunds ({report['refund_count']} returns)  {money(report['refunds'])}",
                      f"Net sales  {money(report['net_sales'])}", "", "PAYMENT BREAKDOWN"])
        for tender in report["payments"]:
            net = tender["sales"] - tender["refunds"]
            lines.append(f"{tender['method']}  Sales {money(tender['sales'])}  "
                         f"Refunds {money(tender['refunds'])}  Net {money(net)}")
        if not report["payments"]:
            lines.append("No sales or refunds recorded.")
        lines.extend(["", "CASH MOVEMENTS FOR THE DAY",
                      f"Cash in {money(report['cash_in'])}  |  Cash out {money(report['cash_out'])}",
                      "", "REGISTER SHIFTS CLOSED ON THIS DATE"])
        shifts = report["shifts"]
        for shift in shifts:
            lines.append(f"Shift #{shift['id']} · {shift['cashier']} · Opened {shift['opened_on']}")
            lines.append(f"  Float {money(shift['opening_cash'])}  Expected {money(shift['expected_cash'])}  "
                         f"Counted {money(shift['counted_cash'])}  Variance {money(shift['variance'])}")
        if shifts:
            lines.append("Register totals  " + "  |  ".join(
                f"{label} {money(sum(shift[key] for shift in shifts))}"
                for label, key in (("Float", "opening_cash"), ("Expected", "expected_cash"),
                                   ("Counted", "counted_cash"), ("Variance", "variance"))))
        else:
            lines.append("No shifts closed on this date.")
        if report.get("approved_overrides"):
            lines.extend(["", "SUPERVISOR-APPROVED PRICE OVERRIDES"])
            lines.extend(f"{entry['username']} · {entry['details']}" for entry in report["approved_overrides"])
        if report.get("approved_refunds"):
            lines.extend(["", "SUPERVISOR-APPROVED REFUNDS"])
            lines.extend(f"{entry['username']} · {entry['details']}" for entry in report["approved_refunds"])
        if report["cash_sales_without_shift"]:
            lines.extend(["", f"Cash sales without an assigned shift: {report['cash_sales_without_shift']}"])
        if report["open_shifts"]:
            lines.extend(["", "Close these shifts before finalizing the day:"])
            lines.extend(f"  Shift #{shift['id']} · {shift['cashier']}" for shift in report["open_shifts"])
        return "\n".join(lines)


    def refresh_reports(self):
        if not self.is_admin(): return
        rows = db.list_sales()
        self._fill_table(self.report_table, rows, lambda r: [r["id"], r["created_at"], r["payment_method"], money(r["total"]), r["cashier"]])

    def export_sales(self):
        if not self.require_admin(): return
        path, _ = QFileDialog.getSaveFileName(self, self.t("export_csv"), "sales_report.csv", "CSV files (*.csv)")
        if not path: return
        rows = db.list_sales()
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file); writer.writerow(["Sale ID", "Date", "Payment", "Total USD", "Cashier", "Cash received", "Change"])
                writer.writerows([[r["id"], r["created_at"], r["payment_method"], r["total"], r["cashier"], r["amount_tendered"], r["change_due"]] for r in rows])
        except OSError as exc: QMessageBox.warning(self, self.t("app"), str(exc))

    def refresh_users(self):
        if not self.is_admin(): return
        rows = db.list_users(); self.user_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            values = [row["username"], self.t("admin") if row["role"] == "admin" else self.t("cashier_role"), self.t("active") if row["active"] else self.t("inactive"), row["created_at"]]
            for j, value in enumerate(values): self.user_table.setItem(i, j, QTableWidgetItem(str(value)))
            self.user_table.item(i, 0).setData(Qt.UserRole, row["id"])

    def _selected_user(self):
        row = self.user_table.currentRow()
        if row < 0: return None
        user_id = self.user_table.item(row, 0).data(Qt.UserRole)
        return db.get_user(user_id)

    def create_user(self):
        if not self.require_admin(): return
        dialog = UserDialog(self.t, self)
        if dialog.exec() != QDialog.Accepted: return
        try: db.create_user(dialog.username.text(), dialog.password.text(), dialog.role.currentData())
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        QMessageBox.information(self, self.t("app"), self.t("user_created")); self.refresh_users()

    def toggle_user(self):
        if not self.require_admin(): return
        user = self._selected_user()
        if not user: QMessageBox.information(self, self.t("app"), self.t("select_product")); return
        if user["id"] == self.current_user["id"]:
            QMessageBox.warning(self, self.t("app"), "You cannot disable the account currently in use."); return
        db.set_user_active(user["id"], not bool(user["active"])); self.refresh_users()

    def reset_user_password(self):
        if not self.require_admin(): return
        user = self._selected_user()
        if not user: QMessageBox.information(self, self.t("app"), self.t("select_product")); return
        password, ok = QInputDialog.getText(self, self.t("reset_password"), self.t("password"))
        if not ok: return
        try: db.reset_user_password(user["id"], password)
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        QMessageBox.information(self, self.t("app"), "Password updated.")

    def save_settings(self):
        if not self.require_admin(): return
        db.set_setting("store_name", self.store_name_input.text().strip() or "Retail POS")
        db.set_setting("low_stock_threshold", self.threshold_input.value())
        db.set_setting("auto_backup_enabled", "1" if self.auto_backup_checkbox.isChecked() else "0")
        try:
            parse_prefix_rules(self.scale_prefixes_input.text())
        except ValueError as exc:
            QMessageBox.warning(self, self.t("app"), str(exc)); return
        db.set_setting("scale_barcode_enabled", "1" if self.scale_barcode_checkbox.isChecked() else "0")
        db.set_setting("scale_barcode_prefixes", self.scale_prefixes_input.text().strip())
        old_url = network.get_server_url()
        try:
            new_url = network.set_server_url(self.server_url_input.text())
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), str(exc)); return
        if old_url != new_url:
            if new_url:
                try:
                    health = network.request("GET", "/health")
                    QMessageBox.information(self, self.t("app"), f"Central server reachable ({health.get('status','unknown')}). Restart the POS to sign in through it.")
                except Exception as exc:
                    QMessageBox.warning(self, self.t("app"), f"Server URL saved, but it could not be reached: {exc}\nCheck the address and restart after the server is available.")
            else:
                QMessageBox.information(self, self.t("app"), "Local database selected. Restart the POS to apply the change.")
            return
        QMessageBox.information(self, self.t("app"), "Settings saved."); self.refresh_dashboard()

    def backup_db(self):
        if not self.require_admin(): return
        suggested = BACKUP_DIR / f"retail_pos_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        path, _ = QFileDialog.getSaveFileName(self, self.t("backup"), str(suggested), "SQLite database (*.db)")
        if not path: return
        try: db.backup_database(path)
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        QMessageBox.information(self, self.t("app"), self.t("backup_done"))

    def restore_db(self):
        if not self.require_admin(): return
        if network.enabled():
            QMessageBox.warning(self, self.t("app"), "For a central installation, stop the POS server and restore the backup on the server PC.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose backup to restore", str(BACKUP_DIR), "SQLite database (*.db)")
        if not path: return
        answer = QMessageBox.warning(self, "Restore database", "This will replace the current product, sales, user and inventory data. Make a backup first. Continue?", QMessageBox.Yes | QMessageBox.No)
        if answer != QMessageBox.Yes: return
        try:
            emergency = BACKUP_DIR / f"before_restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
            db.backup_database(emergency)
            db.restore_database(path)
        except Exception as exc:
            QMessageBox.critical(self, self.t("app"), f"Restore failed: {exc}"); return
        QMessageBox.information(self, self.t("app"), "Backup restored. Close and restart the POS to reload the restored accounts and data.")
        self.close()

    def maybe_auto_backup(self):
        if not self.is_admin():
            return
        try:
            result = db.maybe_startup_backup(self.current_user["username"])
            if not result["ok"]:
                raise RuntimeError(result["error"])
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), f"Automatic backup failed: {exc}")
        self.refresh_backup_status()

    def backup_status_text(self):
        try:
            status = db.backup_status()
            successful = status["last_success"]
            location = "central host" if network.enabled() else "this computer"
            if successful:
                text = (f"Last verified backup on {location}: {successful['verified_at']} UTC"
                        f"\nRestore test passed. File: {successful['path']}")
                if not successful["available"]:
                    text += "\nThe backup file is missing. Create another backup."
            else:
                text = f"No verified backup has been recorded on {location}."
            latest = status["latest"]
            if latest and latest["status"] == "FAILED":
                text += f"\nThe latest backup failed: {latest['error']}\nUse Back up and verify now in Settings to retry."
            elif latest and latest["status"] == "PENDING":
                text += "\nThe latest backup has not completed verification. Retry if it was interrupted."
            if db.get_setting("auto_backup_enabled", "1") != "1":
                text += "\nAutomatic backups are disabled."
            return text
        except Exception as exc:
            return f"Backup status could not be loaded: {exc}"

    def refresh_backup_status(self):
        if self.is_admin():
            self.backup_status_label.setText(self.backup_status_text())

    def run_verified_backup(self):
        if not self.require_admin():
            return
        self.verify_backup_button.setEnabled(False)
        try:
            result = db.run_verified_backup("manual", self.current_user["username"])
            if not result["ok"]:
                raise RuntimeError(result["error"])
            QMessageBox.information(self, self.t("app"), "Backup saved. Restoring it into a separate database passed verification.")
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), f"Backup failed: {exc}")
        finally:
            self.verify_backup_button.setEnabled(True)
            self.refresh_backup_status()

    # --- Customers, suppliers and purchasing --------------------------------
    def refresh_customer_selector(self):
        if not hasattr(self, "customer_combo"):
            return
        current = self.customer_combo.currentData()
        self.customer_combo.blockSignals(True)
        self.customer_combo.clear(); self.customer_combo.addItem("Walk-in customer", None)
        try:
            for customer in db.list_customers():
                self.customer_combo.addItem(f"{customer['name']} · {customer['phone'] or 'no phone'} · {customer['points']} pts", customer["id"])
        except Exception:
            pass
        idx = self.customer_combo.findData(current)
        if idx >= 0: self.customer_combo.setCurrentIndex(idx)
        self.customer_combo.blockSignals(False)

    def refresh_customers(self):
        if not self.is_admin() or not hasattr(self, "customer_table"):
            return
        rows = db.list_customers(self.customer_search.text().strip())
        self._fill_table(self.customer_table, rows, lambda r: [r["name"], r["phone"], r["email"], r["points"], r["created_at"]])
        self.refresh_customer_selector()

    def add_customer(self):
        if not self.require_admin(): return
        name, ok = QInputDialog.getText(self, "New customer", "Customer name")
        if not ok: return
        phone, ok = QInputDialog.getText(self, "New customer", "Phone number")
        if not ok: return
        email, ok = QInputDialog.getText(self, "New customer", "Email (optional)")
        if not ok: return
        try: db.create_customer(name, phone, email)
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_customers()

    def refresh_suppliers(self):
        if not self.is_admin() or not hasattr(self, "supplier_table"): return
        rows = db.list_suppliers()
        self._fill_table(self.supplier_table, rows, lambda r: [r["name"], r["contact_name"], r["phone"], r["email"], r["address"], money(r["balance"])])

    def add_supplier(self):
        if not self.require_admin(): return
        name, ok = QInputDialog.getText(self, "New supplier", "Supplier name")
        if not ok: return
        contact, ok = QInputDialog.getText(self, "New supplier", "Contact person (optional)")
        if not ok: return
        phone, ok = QInputDialog.getText(self, "New supplier", "Phone")
        if not ok: return
        email, ok = QInputDialog.getText(self, "New supplier", "Email")
        if not ok: return
        address, ok = QInputDialog.getText(self, "New supplier", "Address")
        if not ok: return
        try: db.create_supplier(name, contact, phone, email, address)
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_suppliers()

    def record_supplier_payment(self):
        if not self.require_admin(): return
        suppliers = db.list_suppliers()
        outstanding = [x for x in suppliers if float(x["balance"]) > 0]
        if not outstanding:
            QMessageBox.information(self, self.t("app"), "No supplier balances are outstanding."); return
        options = [f"{x['name']} · balance {money(x['balance'])}" for x in outstanding]
        choice, ok = QInputDialog.getItem(self, "Supplier payment", "Select supplier", options, 0, False)
        if not ok: return
        supplier = outstanding[options.index(choice)]
        amount, ok = QInputDialog.getDouble(self, "Supplier payment", "Payment amount ($)", float(supplier["balance"]), 0.01, float(supplier["balance"]), 2)
        if not ok: return
        note, ok = QInputDialog.getText(self, "Supplier payment", "Reference / note")
        if not ok: return
        try: db.record_supplier_payment(supplier["id"], amount, note, self.current_user["username"])
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_suppliers()

    def refresh_purchases(self):
        if not self.is_admin() or not hasattr(self, "purchase_table"): return
        rows = db.list_purchases()
        self._fill_table(self.purchase_table, rows, lambda r: [f"#{r['id']}", r["created_at"], r["supplier_name"], money(r["total"]), money(r["paid_amount"]), money(float(r["total"])-float(r["paid_amount"])), r["created_by"]])

    def receive_purchase(self):
        if not self.require_admin(): return
        suppliers = db.list_suppliers()
        if not suppliers:
            QMessageBox.information(self, self.t("app"), "Add a supplier before receiving a purchase.")
            self.add_supplier(); suppliers = db.list_suppliers()
            if not suppliers: return
        options = [f"{x['name']} · {x['phone']}" for x in suppliers]
        choice, ok = QInputDialog.getItem(self, "Receive purchase", "Supplier", options, 0, False)
        if not ok: return
        supplier = suppliers[options.index(choice)]
        lines = []
        while True:
            barcode, ok = QInputDialog.getText(self, "Receive purchase", "Scan or enter product barcode")
            if not ok: return
            product = db.find_product_by_barcode(barcode.strip())
            if not product:
                QMessageBox.warning(self, self.t("app"), f"Product not found: {barcode}. Add it in Products first.")
                continue
            package_units = db.list_product_units(product["id"])
            selected_unit = None
            if package_units:
                unit_options = [f"{product.get('base_unit', 'piece')} (base unit ×1)"] + [f"{u['unit_name']} (×{float(u['conversion_factor']):g})" for u in package_units]
                unit_choice, ok = QInputDialog.getItem(self, "Receive purchase", "Purchase unit", unit_options, 0, False)
                if not ok: return
                if unit_options.index(unit_choice) > 0: selected_unit = package_units[unit_options.index(unit_choice)-1]
            unit_name = selected_unit["unit_name"] if selected_unit else product.get("base_unit", "piece")
            qty, ok = QInputDialog.getDouble(self, "Receive purchase", f"Quantity ({unit_name}) for {product['name']}", 1, 0.001, 1000000, 3)
            if not ok: return
            cost, ok = QInputDialog.getDouble(self, "Receive purchase", f"Purchase cost per {unit_name} for {product['name']} ($)", float(product["cost_price"]) * (float(selected_unit["conversion_factor"]) if selected_unit else 1), 0, 10000000, 2)
            if not ok: return
            batch_number, ok = QInputDialog.getText(self, "Receive purchase", f"Batch / lot number for {product['name']} (optional)")
            if not ok: return
            expiry_date, ok = QInputDialog.getText(self, "Receive purchase", f"Expiry date for {product['name']} (YYYY-MM-DD, leave blank if not applicable)")
            if not ok: return
            if expiry_date.strip():
                try: datetime.strptime(expiry_date.strip(), "%Y-%m-%d")
                except ValueError:
                    QMessageBox.warning(self, self.t("app"), "Expiry date must use YYYY-MM-DD."); return
            lines.append({"product_id": product["id"], "quantity": qty, "unit_cost": cost,
                          "unit_id": int(selected_unit["id"]) if selected_unit else None,
                          "unit_name": unit_name, "batch_number": batch_number.strip(), "expiry_date": expiry_date.strip() or None})
            again = QMessageBox.question(self, "Receive purchase", "Add another product line?", QMessageBox.Yes | QMessageBox.No)
            if again != QMessageBox.Yes: break
        paid, ok = QInputDialog.getDouble(self, "Receive purchase", "Amount paid to supplier now ($)", 0, 0, 1000000000, 2)
        if not ok: return
        try:
            purchase_id, total = db.receive_purchase(supplier["id"], lines, self.current_user["username"], paid_amount=paid)
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), str(exc)); return
        QMessageBox.information(self, self.t("app"), f"Purchase #{purchase_id} received. Total: {money(total)}\nStock and product costs updated.")
        self.refresh_all()

    # --- Cash register shifts and reconciliation ----------------------------
    def ensure_cash_shift(self):
        try:
            if db.active_shift(self.current_user["username"]):
                self.refresh_cash(); return
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), str(exc)); return
        answer = QMessageBox.question(self, "Cash register", "No open cash shift was found. Open a shift now?", QMessageBox.Yes | QMessageBox.No)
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
                )
            else:
                self.cash_status.setText("No open shift for this user. Open a shift and enter the starting cash float before selling.")
            rows = db.list_cash_shifts()
            if not self.is_admin(): rows = [r for r in rows if r["cashier"] == self.current_user["username"]]
            self._fill_table(self.shift_table, rows, lambda r: [r["id"], r["cashier"], r["opened_at"], money(r["opening_cash"]), money(r["counted_cash"] or 0), money(r["variance"] or 0), r["status"]])
        except Exception as exc:
            self.cash_status.setText(f"Cash register unavailable: {exc}")

    def open_shift(self):
        if db.active_shift(self.current_user["username"]):
            QMessageBox.information(self, "Cash register", "You already have an open shift."); self.refresh_cash(); return
        amount, ok = QInputDialog.getDouble(self, "Open cash shift", "Opening cash float ($)", 0, 0, 999999999, 2)
        if not ok: return
        try: shift_id = db.open_cash_shift(self.current_user["username"], amount)
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        QMessageBox.information(self, "Cash register", f"Shift #{shift_id} opened with {money(amount)}.")
        self.refresh_cash(); self.show_page("checkout")

    def record_cash_movement(self, movement_type):
        amount, ok = QInputDialog.getDouble(self, "Cash movement", "Amount ($)", 0, 0.01, 999999999, 2)
        if not ok: return
        note, ok = QInputDialog.getText(self, "Cash movement", "Reason / note")
        if not ok: return
        try: db.cash_movement(self.current_user["username"], movement_type, amount, note)
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_cash()

    def close_shift(self):
        shift = db.active_shift(self.current_user["username"])
        if not shift:
            QMessageBox.information(self, "Cash register", "There is no open shift to close."); return
        summary = db.cash_shift_summary(shift["id"])
        expected = float(summary["expected_cash"])
        counted, ok = QInputDialog.getDouble(self, "Close shift", f"Count the cash in the drawer.\nExpected cash: {money(expected)}\n\nCounted cash ($)", expected, 0, 999999999, 2)
        if not ok: return
        try: result = db.close_cash_shift(self.current_user["username"], counted)
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        QMessageBox.information(self, "Shift closing", f"Shift #{result['shift_id']} closed.\nExpected: {money(result['expected_cash'])}\nCounted: {money(result['counted_cash'])}\nDifference: {money(result['variance'])}")
        self.refresh_cash()

    # --- Returns and refunds -------------------------------------------------
    def refresh_returns(self):
        if not self.is_admin() or not hasattr(self, "return_table"): return
        rows = db.list_returns()
        self._fill_table(self.return_table, rows, lambda r: [f"#{r['id']}", f"#{r['sale_id']}", r["created_at"], r["cashier"], money(r["refund_total"]), r["refund_method"], r["reason"]])

    def process_return_dialog(self, sale_id=None, *, parent=None):
        is_admin = self.is_admin()
        if not is_admin and sale_id is None:
            return
        parent = parent or self
        cashier = self.current_user["username"]
        scope = None if is_admin else cashier
        if sale_id is None:
            sale_id, ok = QInputDialog.getInt(parent, "Process return", "Original sale number", 1, 1, 999999999)
            if not ok:
                return
        try:
            sale, items = db.sale_detail(sale_id, cashier_scope=scope)
        except Exception as exc:
            QMessageBox.warning(parent, self.t("app"), str(exc))
            return
        if not sale:
            QMessageBox.warning(parent, self.t("app"), "Sale number not found."); return
        eligible = [x for x in items if float(x["quantity"])-float(x["returned_qty"]) > 1e-9]
        if not eligible:
            QMessageBox.information(parent, self.t("app"), "All quantities on this sale have already been returned."); return
        options = [f"Line #{x['id']} · {x['product_name']} · sold {x['quantity']:g} · already returned {x['returned_qty']:g} · line paid {money(x['line_total'])}" for x in eligible]
        choice, ok = QInputDialog.getItem(parent, "Process return", "Select returned product", options, 0, False)
        if not ok: return
        item = eligible[options.index(choice)]; remaining = float(item["quantity"])-float(item["returned_qty"])
        qty, ok = QInputDialog.getDouble(parent, "Process return", f"Quantity to return (max {remaining:g})", 1, 0.001, remaining, 3)
        if not ok: return
        restock = QMessageBox.question(parent, "Restock item?", "Is the returned item suitable to put back into inventory?", QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes
        reason, ok = QInputDialog.getText(parent, "Process return", "Reason for return")
        if not ok: return
        methods = ["Cash", "Card", "Other"]
        original_method = sale["payment_method"]
        default_method = methods.index(original_method) if original_method in methods else 0
        method, ok = QInputDialog.getItem(parent, "Refund method", "Refund using", methods, default_method, False)
        if not ok:
            return
        try:
            if is_admin:
                return_id, refund = db.process_return(item["id"], qty, restock, cashier, reason, method)
            else:
                reason = reason.strip()
                if not reason or len(reason) > 250:
                    raise ValueError("Enter a reason of 1 to 250 characters.")
                quote = db.quote_return(item["id"], qty, cashier_scope=scope)
                disposition = "Return to stock" if restock else "Do not restock"
                summary = (
                    f"Receipt #{quote['sale_id']} · Cashier {cashier}\n"
                    f"{qty:g} × {quote['product_name']}\n"
                    f"Refund {money(quote['refund'])} via {method}\n{disposition}\nReason: {reason}"
                )
                approval = SupervisorApprovalDialog(summary, "Approve and record refund", parent)
                if approval.exec() != QDialog.Accepted:
                    return
                return_id, refund = db.process_approved_return(
                    item["id"], qty, restock, cashier, reason, method, approval.username.text(),
                    approval.password.text(), quote["refund"], quote["returned_quantity"],
                )
        except Exception as exc:
            QMessageBox.warning(parent, self.t("app"), str(exc))
            return
        QMessageBox.information(parent, self.t("app"), f"Return #{return_id} recorded. Refund: {money(refund)}")
        self.refresh_all()

    # --- Expenses and profit reports ----------------------------------------
    def refresh_finance(self):
        if not self.is_admin() or not hasattr(self, "finance_summary_label"): return
        start = self.finance_start.date().toString("yyyy-MM-dd"); end = self.finance_end.date().toString("yyyy-MM-dd")
        if start > end:
            self.finance_summary_label.setText("Start date must be before end date."); return
        r = db.financial_summary(start, end)
        self.finance_summary_label.setText(
            f"<b>Financial summary ({start} to {end})</b><br>"
            f"Gross sales: {money(r['gross_sales'])} &nbsp; | &nbsp; Refunds: {money(r['refunds'])} &nbsp; | &nbsp; Net sales: <b>{money(r['net_sales'])}</b><br>"
            f"Cost of goods sold (net of restocked returns): {money(r['cost_of_goods'])}<br>"
            f"Gross profit: <b>{money(r['gross_profit'])}</b> &nbsp; | &nbsp; Expenses: {money(r['expenses'])}<br>"
            f"Net profit: <span style='font-size:20px;color:#047857'><b>{money(r['net_profit'])}</b></span>"
        )
        expenses = db.list_expenses()
        expenses = [x for x in expenses if start <= str(x["created_at"])[:10] <= end]
        self._fill_table(self.expense_table, expenses, lambda x: [x["created_at"], x["category"], x["description"], money(x["amount"]), x["created_by"]])

    def add_expense(self):
        if not self.require_admin(): return
        category, ok = QInputDialog.getText(self, "Add expense", "Expense category (rent, utilities, delivery, etc.)")
        if not ok: return
        description, ok = QInputDialog.getText(self, "Add expense", "Description")
        if not ok: return
        amount, ok = QInputDialog.getDouble(self, "Add expense", "Amount ($)", 0, 0.01, 999999999, 2)
        if not ok: return
        try: db.add_expense(category, description, amount, self.current_user["username"])
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_finance()

    # --- Barcode labels ------------------------------------------------------
    def refresh_labels(self):
        if not self.is_admin() or not hasattr(self, "label_table"): return
        rows = db.search_products(self.label_search.text().strip(), active_only=True)
        self.label_table.setRowCount(len(rows))
        for i, product in enumerate(rows):
            values = [product["barcode"] or "", product["name"], money(product["price"]), f"{product['stock']:g}"]
            for j, value in enumerate(values): self.label_table.setItem(i, j, QTableWidgetItem(str(value)))
            self.label_table.item(i, 0).setData(Qt.UserRole, product["id"])

    def print_barcode_labels(self):
        if not self.require_admin(): return
        product_id = self._selected_id(self.label_table)
        product = db.get_product(product_id) if product_id else None
        if not product:
            QMessageBox.information(self, self.t("app"), "Select a product first."); return
        if not product["barcode"]:
            QMessageBox.warning(self, self.t("app"), "This product has no barcode. Add one before printing a label."); return
        copies, ok = QInputDialog.getInt(self, "Print barcode labels", "Number of labels", 1, 1, 500)
        if not ok: return
        try:
            from barcode import get as get_barcode
            from barcode.writer import ImageWriter
            with tempfile.TemporaryDirectory() as tmp:
                barcode_obj = get_barcode("code128", product["barcode"], writer=ImageWriter())
                image_file = Path(barcode_obj.save(str(Path(tmp) / "barcode"), options={"write_text": True, "module_height": 12, "font_size": 9, "quiet_zone": 2}))
                image_url = QUrl.fromLocalFile(str(image_file)).toString()
                cells = [f"<td style='border:1px solid #999;padding:8px;width:48%;text-align:center'><b>{product['name']}</b><br><img src='{image_url}' width='220'><br><b>{money(product['price'])}</b></td>" for _ in range(copies)]
                table_rows = "".join("<tr>" + "".join(cells[i:i+2]) + "</tr>" for i in range(0, len(cells), 2))
                html = "<html><body><table cellspacing='8'>" + table_rows + "</table></body></html>"
                document = QTextDocument(); document.setHtml(html)
                printer = QPrinter(QPrinter.HighResolution)
                dialog = QPrintDialog(printer, self)
                if dialog.exec() == QDialog.Accepted: document.print_(printer)
        except ImportError:
            QMessageBox.warning(self, self.t("app"), "Barcode label printing requires python-barcode. Reinstall the project requirements.")
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), str(exc))

    # --- Activity log --------------------------------------------------------
    # --- Stocktaking and package-unit conversions --------------------------
    def _selected_stocktake_id(self):
        row = self.stocktake_sessions_table.currentRow()
        if row < 0: return None
        item = self.stocktake_sessions_table.item(row, 0)
        return item.data(Qt.UserRole) if item else None

    def _selected_stocktake_product_id(self):
        row = self.stocktake_lines_table.currentRow()
        if row < 0: return None
        item = self.stocktake_lines_table.item(row, 0)
        return item.data(Qt.UserRole) if item else None

    def start_stocktake(self):
        if not self.require_admin(): return
        try:
            session_id = db.create_stocktake(self.current_user["username"], self.stocktake_notes.text())
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.stocktake_notes.clear(); self.refresh_stocktake()
        for row in range(self.stocktake_sessions_table.rowCount()):
            item = self.stocktake_sessions_table.item(row, 0)
            if item and item.data(Qt.UserRole) == session_id:
                self.stocktake_sessions_table.selectRow(row); break
        QMessageBox.information(self, self.t("app"), f"Stocktake session #{session_id} created. Count only the products in the selected area; approval adjusts counted products only.")

    def refresh_stocktake(self):
        if not self.is_admin() or not hasattr(self, "stocktake_sessions_table"): return
        selected = self._selected_stocktake_id()
        rows = db.list_stocktakes()
        self.stocktake_sessions_table.setRowCount(len(rows))
        for idx, row in enumerate(rows):
            vals = [row["reference"], row["status"], row["created_at"], row["created_by"], f"{row['counted_count'] or 0}/{row['products_count'] or 0}", f"{float(row['absolute_variance'] or 0):g}"]
            for col, value in enumerate(vals): self.stocktake_sessions_table.setItem(idx, col, QTableWidgetItem(str(value)))
            self.stocktake_sessions_table.item(idx, 0).setData(Qt.UserRole, int(row["id"]))
            if selected == row["id"]: self.stocktake_sessions_table.selectRow(idx)
        if self.stocktake_sessions_table.currentRow() < 0 and rows:
            self.stocktake_sessions_table.selectRow(0)
        self.refresh_stocktake_lines()

    def refresh_stocktake_lines(self):
        if not hasattr(self, "stocktake_lines_table"): return
        sid = self._selected_stocktake_id()
        rows = db.stocktake_lines(sid) if sid else []
        self.stocktake_lines_table.setRowCount(len(rows))
        for idx, row in enumerate(rows):
            variance = float(row["variance"])
            vals = [row["product_name"], f"{float(row['book_qty']):g}", f"{float(row['counted_qty']):g}" if row["counted"] else "NOT COUNTED", f"{variance:+g}" if row["counted"] else "—", row["base_unit"], row["last_counted_by"] or ""]
            for col, value in enumerate(vals): self.stocktake_lines_table.setItem(idx, col, QTableWidgetItem(str(value)))
            self.stocktake_lines_table.item(idx, 0).setData(Qt.UserRole, int(row["product_id"]))
        self.stocktake_product = None
        self.stocktake_product_label.setText(self.t("no_product_selected"))

    def find_stocktake_product(self):
        if not self.require_admin(): return
        result = db.resolve_stocktake_code(self.stocktake_scan.text())
        if not result:
            matches = db.search_products(self.stocktake_scan.text())
            if matches:
                result = {"product_id": int(matches[0]["id"]), "product_name": matches[0]["name"], "unit_id": None,
                          "unit_name": matches[0].get("base_unit", "piece") if isinstance(matches[0], dict) else matches[0]["base_unit"],
                          "conversion_factor": 1.0, "barcode": matches[0]["barcode"] or ""}
        if not result:
            QMessageBox.warning(self, self.t("app"), "Product or packaging barcode not found."); return
        self.stocktake_product = dict(result)
        self.stocktake_product_label.setText(f"{result['product_name']} · default unit: {result['unit_name']}")
        self.stocktake_unit_combo.clear()
        product = db.get_product(result["product_id"])
        base_unit = product.get("base_unit", "piece") if isinstance(product, dict) else (product["base_unit"] or "piece")
        self.stocktake_unit_combo.addItem(f"{base_unit} (base ×1)", None)
        selected_index = 0
        for unit in db.list_product_units(result["product_id"]):
            self.stocktake_unit_combo.addItem(f"{unit['unit_name']} (×{float(unit['conversion_factor']):g})", int(unit["id"]))
            if result.get("unit_id") and int(unit["id"]) == int(result["unit_id"]): selected_index = self.stocktake_unit_combo.count()-1
        self.stocktake_unit_combo.setCurrentIndex(selected_index)
        self.stocktake_quantity.setValue(1)
        self.stocktake_quantity.setFocus()

    def save_stocktake_count(self, replace):
        if not self.require_admin(): return
        sid = self._selected_stocktake_id()
        if not sid:
            QMessageBox.warning(self, self.t("app"), "Start or select a draft stocktake session first."); return
        if not self.stocktake_product:
            QMessageBox.warning(self, self.t("app"), "Scan or find a product first."); return
        try:
            db.record_stocktake_count(sid, self.stocktake_product["product_id"], self.stocktake_unit_combo.currentData(),
                                      self.stocktake_quantity.value(), self.current_user["username"], replace=replace)
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.stocktake_scan.clear(); self.stocktake_quantity.setValue(1); self.refresh_stocktake_lines(); self.stocktake_scan.setFocus()

    def approve_stocktake(self):
        if not self.require_admin(): return
        sid = self._selected_stocktake_id()
        if not sid: return
        if QMessageBox.question(self, self.t("app"), "Approve this stocktake and apply physical-count variances to inventory? Products must not have changed since their count.", QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes: return
        try:
            result = db.approve_stocktake(sid, self.current_user["username"])
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), str(exc)); return
        QMessageBox.information(self, self.t("app"), f"Stocktake approved. Counted {result['products_counted']} products; adjusted {result['adjusted_products']} products.")
        self.refresh_all(); self.refresh_stocktake()

    def cancel_stocktake(self):
        if not self.require_admin(): return
        sid = self._selected_stocktake_id()
        if not sid: return
        if QMessageBox.question(self, self.t("app"), "Cancel this draft stocktake?", QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes: return
        try: db.cancel_stocktake(sid, self.current_user["username"])
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_stocktake()

    def manage_package_units(self):
        if not self.require_admin(): return
        if not self.stocktake_product:
            QMessageBox.information(self, self.t("app"), "Find a product first."); return
        product_id = self.stocktake_product["product_id"]
        product = db.get_product(product_id)
        product_name = product["name"]
        from PySide6.QtWidgets import QDialog, QFormLayout, QTableWidget, QHeaderView
        dialog = QDialog(self); dialog.setWindowTitle(f"Packaging conversions · {product_name}"); dialog.resize(640, 440)
        layout = QVBoxLayout(dialog); table = self._new_table(["Unit", "Base units per package", "Package barcode"]); layout.addWidget(table, 1)
        form = QFormLayout(); name_input = QLineEdit(); name_input.setPlaceholderText("e.g. pack, carton, case")
        factor_input = QDoubleSpinBox(); factor_input.setRange(0.000001, 1000000); factor_input.setDecimals(6); factor_input.setValue(6)
        barcode_input = QLineEdit(); barcode_input.setPlaceholderText("Optional unique carton/pack barcode")
        form.addRow("Package name", name_input); form.addRow(f"How many {product.get('base_unit','piece') if isinstance(product,dict) else product['base_unit']} per package", factor_input); form.addRow("Package barcode", barcode_input); layout.addLayout(form)
        def reload_units():
            units = db.list_product_units(product_id); table.setRowCount(len(units))
            for i, unit in enumerate(units):
                for j, value in enumerate([unit["unit_name"], f"{float(unit['conversion_factor']):g}", unit["barcode"] or ""]): table.setItem(i,j,QTableWidgetItem(str(value)))
                table.item(i,0).setData(Qt.UserRole, int(unit["id"]))
        def add_unit():
            try: db.save_product_unit(product_id, name_input.text(), factor_input.value(), barcode_input.text(), self.current_user["username"])
            except Exception as exc: QMessageBox.warning(dialog, self.t("app"), str(exc)); return
            name_input.clear(); barcode_input.clear(); reload_units()
        def delete_unit():
            row = table.currentRow()
            if row < 0: return
            db.delete_product_unit(table.item(row,0).data(Qt.UserRole), self.current_user["username"]); reload_units()
        actions = QHBoxLayout(); add = QPushButton("Add / update unit"); add.setObjectName("primary"); add.clicked.connect(add_unit)
        remove = QPushButton("Remove selected unit"); remove.setObjectName("danger"); remove.clicked.connect(delete_unit)
        close = QPushButton("Close"); close.clicked.connect(dialog.accept)
        actions.addWidget(add); actions.addWidget(remove); actions.addStretch(); actions.addWidget(close); layout.addLayout(actions)
        reload_units(); dialog.exec()

    def refresh_activity(self):
        if not self.is_admin() or not hasattr(self, "activity_table"): return
        rows = db.activity_log()
        self._fill_table(self.activity_table, rows, lambda r: [r["created_at"], r["username"], r["action"], r["details"]])
