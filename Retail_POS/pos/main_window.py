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
from .receipts import format_receipt, money, currency_symbol, configure_currency
from .theme import STYLESHEET
from . import network
from .scale_barcodes import decode_scale_barcode, parse_prefix_rules
from .screens.dashboard import DashboardScreen
from .screens.home import HomeScreen
from .screens.lock import LockScreen
from .screens.delivery import DeliveryScreen
from .screens.checkout import CheckoutScreen
from .screens.stock import StockScreens
from .screens.business import BusinessScreens
from .screens.cash import CashScreen
from .screens.system import SystemScreens


class MainWindow(HomeScreen, LockScreen, DeliveryScreen, DashboardScreen, CheckoutScreen, StockScreens, BusinessScreens, CashScreen, SystemScreens, QMainWindow):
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
        self.apply_currency()
        self.setMinimumSize(1080, 690)
        self.resize(1320, 820)
        self._tracked_texts = []   # (widget, setter, English text) re-translated on language change
        self._tracked_tables = []  # (table, English headers)
        self._building = True
        self._build_ui()
        self._make_lock()
        self._building = False
        self._translate_ui()
        self.apply_touch_mode()
        self.refresh_all()
        self.show_page("home")
        # Cashiers need an opening float before their first sale in a shift.
        QTimer.singleShot(250, self.ensure_cash_shift)
        QTimer.singleShot(1800, self.maybe_auto_backup)

    def apply_currency(self):
        try:
            configure_currency(db.get_setting("currency_symbol", "$"), db.get_setting("currency_symbol_after", "0") == "1")
        except Exception:
            configure_currency("$", False)

    def t(self, key):
        text = TRANSLATIONS[self.language].get(key, TRANSLATIONS["en"].get(key, key))
        return text.replace("($)", f"({currency_symbol()})")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "lock_overlay"):
            self.keep_lock_overlay_sized()
        if hasattr(self, "cart_table"):
            self.cart_table.setColumnHidden(1, self.width() < 1360)

    def is_admin(self):
        return self.current_user.get("role") == "admin"

    def is_manager(self):
        """Administrator or supervisor: may approve, change prices, process returns and close the day."""
        return self.current_user.get("role") in ("admin", "supervisor")

    def allowed_pages(self):
        """Pages this user may open, or None for every page (administrator)."""
        if self.is_admin():
            return None
        pages = {"home", "dashboard", "checkout", "cash", "settings"}
        if self.is_manager():
            pages |= {"returns", "reports", "delivery"}
        return pages

    def role_label(self, role=None):
        role = role or self.current_user.get("role")
        return {"admin": self.t("admin"), "supervisor": self.t("supervisor_role")}.get(role, self.t("cashier_role"))

    def require_manager(self):
        if not self.is_manager():
            QMessageBox.warning(self, self.t("app"), self.t("manager_only"))
            return False
        return True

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
        self.brand = self._tt(QLabel(), "RETAIL POS"); self.brand.setObjectName("brand"); side.addWidget(self.brand)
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
            ("nav_store", ["home", "dashboard", "checkout", "cash", "returns", "delivery"]),
            ("nav_stock", ["products", "inventory", "stocktake", "expiry", "labels"]),
            ("nav_business", ["customers", "suppliers", "purchases", "reports", "finance"]),
            ("nav_system", ["activity", "users", "settings"]),
        ]
        allowed = self.allowed_pages()
        for group_key, keys in groups:
            keys = [key for key in keys if allowed is None or key in allowed]
            if not keys:
                continue
            section = QWidget()
            section_layout = QVBoxLayout(section)
            section_layout.setContentsMargins(0, 0, 0, 0)
            section_layout.setSpacing(6)
            # The arrow is part of the text (not a Qt arrow icon), so it never overlaps the label in Arabic.
            heading = QPushButton()
            heading.setObjectName("navHeading")
            heading.setCheckable(True)
            heading.setChecked(True)
            heading.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            section_layout.addWidget(heading)
            items = QWidget()
            items_layout = QVBoxLayout(items)
            items_layout.setContentsMargins(0, 0, 0, 0)
            items_layout.setSpacing(3)
            section_layout.addWidget(items)
            heading.toggled.connect(items.setVisible)
            heading.toggled.connect(lambda expanded, k=group_key: self._set_heading_text(k))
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
        self._make_dashboard(); self._make_checkout(); self._make_cash(); self._make_home()
        if self.is_manager():
            self._make_returns(); self._make_reports(); self._make_delivery()
        if self.is_admin():
            self._make_products(); self._make_inventory(); self._make_stocktake(); self._make_expiry(); self._make_customers(); self._make_suppliers(); self._make_purchases()
            self._make_finance(); self._make_labels(); self._make_activity(); self._make_users()
        self._make_settings()
        self.page_indices = {}
        for key in ["home", "dashboard", "checkout", "delivery", "products", "inventory", "stocktake", "expiry", "customers", "suppliers", "purchases", "cash", "returns", "reports", "finance", "labels", "activity", "users", "settings"]:
            if key in self.page_map:
                self.page_indices[key] = self.pages.count()
                self.pages.addWidget(self.page_map[key])
        wrapper = QWidget(); wrapper.setLayout(content)
        outer.addWidget(self.sidebar); outer.addWidget(wrapper, 1)
        self.setStyleSheet(STYLESHEET)

    def _set_heading_text(self, group_key):
        heading = self.nav_groups[group_key][0]
        collapsed_arrow = "◂" if self.language == "ar" else "▸"
        heading.setText(f"{'▾' if heading.isChecked() else collapsed_arrow}  {self.t(group_key).upper()}")
        heading.setStyleSheet("text-align:right;" if self.language == "ar" else "text-align:left;")

    def _tt(self, widget, english, setter="setText"):
        """Set a translated text on a page widget and remember it so a language switch updates it.
        For a combo box item, pass setter=("setItemText", index)."""
        self._tracked_texts.append((widget, setter, english))
        self._apply_tracked(widget, setter, english)
        return widget

    def _apply_tracked(self, widget, setter, english):
        if isinstance(setter, tuple):
            getattr(widget, setter[0])(setter[1], self.t(english))
        else:
            getattr(widget, setter)(self.t(english))

    def _new_table(self, headers):
        table = QTableWidget(0, len(headers)); table.setHorizontalHeaderLabels([self.t(h) for h in headers])
        if getattr(self, "_building", False):
            self._tracked_tables.append((table, list(headers)))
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

    def _translate_ui(self):
        self.setWindowTitle(self.t("app"))
        for widget, setter, english in self._tracked_texts:
            self._apply_tracked(widget, setter, english)
        for table, headers in self._tracked_tables:
            table.setHorizontalHeaderLabels([self.t(h) for h in headers])
        self.user_label.setText(f"{self.current_user['username']} · {self.role_label()}")
        self.language_label.setText(self.t("language"))
        self.language_box.blockSignals(True)
        self.language_box.setCurrentIndex(max(0, self.language_box.findData(self.language)))
        self.language_box.blockSignals(False)
        for group_key in self.nav_groups:
            self._set_heading_text(group_key)
        for key, button in self.nav_buttons.items():
            button.setText(self.t(key).replace("&", "&&"))
            button.setStyleSheet("text-align:right;" if self.language == "ar" else "")
            button.ensurePolished()
        label_width = max(button.fontMetrics().horizontalAdvance(button.text())
                          for button in self.nav_buttons.values())
        self.sidebar.setFixedWidth(max(265, label_width + 26 + 32 + 14))
        self.logout_button.setText(self.t("logout"))
        self.welcome.setText(self.t("welcome")); self.overview.setText(self.t("overview"))
        default_card_keys = ["today_sales", "transactions", "product_count", "low_stock"]
        if self.current_user.get("role") == "cashier":  # a cashier's cards count only their own sales
            default_card_keys[:2] = ["my_sales_today", "my_transactions"]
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
        self.complete_button.setText(f"{self.t('complete_sale')}  (F12)")
        self.customer_label.setText(self.t("customer"))
        self.payment_heading.setText(self.t("payment_panel_title"))
        self.payment_label.setText(self.t("method"))
        self.total_caption.setText(self.t("amount_due"))
        self.hold_sale_button.setText(f"{self.t('hold_sale')} (F8)")
        self.resume_sale_button.setText(f"{self.t('resume_sale')} (F9)")
        self.open_shift_button.setText(self.t("open_shift")); self.cash_in_button.setText(self.t("cash_in")); self.cash_out_button.setText(self.t("cash_out")); self.close_shift_button.setText(self.t("close_shift"))
        if self.is_manager():
            self.process_return_button.setText(self.t("process_return"))
            self.export_button.setText(self.t("export_csv")); self.report_table.setHorizontalHeaderLabels([self.t("sale_id"), self.t("date"), self.t("method"), self.t("amount"), self.t("cashier")])
        if self.is_admin():
            self.add_customer_button.setText(self.t("add_customer")); self.add_supplier_button.setText(self.t("add_supplier")); self.supplier_purchase_button.setText(self.t("receive_purchase")); self.new_purchase_button.setText(self.t("receive_purchase")); self.supplier_payment_button.setText(self.t("Record supplier payment"))
            self.finance_refresh_button.setText(self.t("refresh_report")); self.add_expense_button.setText(self.t("add_expense")); self.print_labels_button.setText(self.t("print_labels"))
            self.label_search.setPlaceholderText(self.t("search"))
            self.product_search.setPlaceholderText(self.t("search")); self.add_product_button.setText(self.t("add_product")); self.edit_product_button.setText(self.t("edit_product")); self.deactivate_product_button.setText(self.t("delete_product"))
            self.product_table.setHorizontalHeaderLabels([self.t("photo_short"), self.t("barcode"), self.t("scale_plu"), self.t("name"), self.t("category"), self.t("base_unit"), self.t("cost_price"), self.t("selling_price"), self.t("stock")])
            self.inventory_search.setPlaceholderText(self.t("search")); self.adjust_button.setText(self.t("adjust_stock"))
            self.inventory_table.setHorizontalHeaderLabels([self.t("barcode"), self.t("name"), self.t("stock"), self.t("selling_price"), self.t("date")])
            self.create_user_button.setText(self.t("create_user")); self.user_toggle_button.setText(self.t("enable") + " / " + self.t("disable")); self.reset_password_button.setText(self.t("reset_password"))
            if hasattr(self, "expiry_table"):
                self.expiry_refresh_button.setText(self.t("Refresh")); self.expiry_writeoff_button.setText(self.t("Write off selected batch"))
                self.expiry_table.setHorizontalHeaderLabels([self.t("Product"), self.t("Barcode"), self.t("Batch"), self.t("Expiry date"), self.t("Days left"), self.t("Remaining qty")])
            if hasattr(self, "stocktake_start_button"):
                self.stocktake_notes.setPlaceholderText(self.t("stocktake_notes_ph")); self.stocktake_start_button.setText(self.t("start_stocktake"))
                self.stocktake_refresh_button.setText(self.t("refresh")); self.stocktake_count_group.setTitle(self.t("count_instructions"))
                self.stocktake_scan.setPlaceholderText(self.t("scan_product_or_carton")); self.stocktake_find_button.setText(self.t("find_product"))
                self.stocktake_manage_units_button.setText(self.t("manage_package_units")); self.stocktake_unit_label.setText(self.t("count_unit"))
                self.stocktake_quantity_label.setText(self.t("quantity")); self.stocktake_add_count_button.setText(self.t("add_count"))
                self.stocktake_replace_count_button.setText(self.t("set_exact_total")); self.stocktake_approve_button.setText(self.t("approve_stocktake"))
                self.stocktake_cancel_button.setText(self.t("cancel_draft")); self.stocktake_sessions_table.setHorizontalHeaderLabels([self.t("Reference"), self.t("Status"), self.t("Created"), self.t("Created by"), self.t("Counted products"), self.t("Variance (base units)")])
                self.stocktake_lines_table.setHorizontalHeaderLabels([self.t("product"), self.t("book_stock"), self.t("physical_count"), self.t("variance"), self.t("base_unit"), self.t("last_counted_by")])
            if self.is_admin():
                self.dashboard_low_table.setHorizontalHeaderLabels([self.t("Product"), self.t("Barcode"), self.t("Stock")])
                self.dashboard_expiry_table.setHorizontalHeaderLabels([self.t("Product"), self.t("Batch"), self.t("Expiry"), self.t("Qty"), self.t("Days")])
                self.dashboard_top_table.setHorizontalHeaderLabels([self.t("Product"), self.t("Qty sold"), self.t("Revenue")])
                self.dashboard_daily_table.setHorizontalHeaderLabels([self.t("Date"), self.t("Sales")])
            self.store_name_input.setText(db.get_setting("store_name", "Retail POS")); self.threshold_input.setValue(int(db.get_setting("low_stock_threshold", "5")))
            self.server_url_input.setText(network.get_server_url())
            self.auto_backup_checkbox.setChecked(db.get_setting("auto_backup_enabled", "1") == "1")
            self.scale_barcode_checkbox.setChecked(db.get_setting("scale_barcode_enabled", "1") == "1")
            self.scale_prefixes_input.setText(db.get_setting("scale_barcode_prefixes", "20=weight,21=price"))
            self.store_address_input.setText(db.get_setting("store_address", ""))
            self.tax_id_input.setText(db.get_setting("tax_id", ""))
            self.currency_code_input.setText(db.get_setting("currency", "USD"))
            self.currency_symbol_input.setText(db.get_setting("currency_symbol", "$"))
            self.currency_after_checkbox.setChecked(db.get_setting("currency_symbol_after", "0") == "1")
            self.default_tax_input.setCurrentText(db.get_setting("default_tax_rate", "0"))
            self.quick_cash_input.setText(db.get_setting("quick_cash", "10,20,50,100"))
            try:
                self.point_value_input.setValue(float(db.get_setting("loyalty_point_value", "0.01") or 0.01))
            except ValueError:
                self.point_value_input.setValue(0.01)
            self.save_settings_button.setText(self.t("save_settings")); self.backup_button.setText(self.t("backup")); self.restore_button.setText(self.t("Restore backup"))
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
        allowed = self.allowed_pages()
        if key not in self.page_map or (allowed is not None and key not in allowed):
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
        if key == "home":
            self.refresh_home()
        if key == "checkout":
            self.refresh_cart()
            self.refresh_till_status()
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
        elif key == "delivery": self.refresh_delivery()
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
        if self.is_manager():
            self.refresh_reports(); self.refresh_returns()
        if self.is_admin():
            self.refresh_products(); self.refresh_inventory(); self.refresh_stocktake(); self.refresh_expiry(); self.refresh_users()
            self.refresh_customers(); self.refresh_suppliers(); self.refresh_purchases(); self.refresh_finance(); self.refresh_labels(); self.refresh_activity()
        self.refresh_cash()
        self.refresh_till_status()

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
