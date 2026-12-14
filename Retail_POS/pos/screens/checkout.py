"""Cash register: scanning, cart, offers, hold/resume, payment and receipt lookup."""
import uuid
import csv
import tempfile
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import Qt, QDate, QTimer, QUrl
from PySide6.QtGui import QPixmap, QIcon, QTextDocument, QKeySequence, QShortcut
from PySide6.QtPrintSupport import QPrinter, QPrintDialog
from PySide6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton,
    QFrame, QComboBox, QStackedWidget, QLineEdit, QTableWidget, QTableWidgetItem, QHeaderView,
    QMessageBox, QDoubleSpinBox, QSpinBox, QFileDialog, QInputDialog, QFormLayout, QDialog,
    QAbstractItemView, QDateEdit, QCheckBox, QGridLayout, QGroupBox, QPlainTextEdit, QScrollArea, QSizePolicy, QToolButton,
    QApplication)
from .. import database as db
from ..auth import ChangePasswordDialog
from ..i18n import TRANSLATIONS
from ..dialogs import ProductDialog, UserDialog, ReceiptDialog, PromotionDialog, SupervisorApprovalDialog
from ..images import save_product_image, absolute_image_path, remove_product_image
from ..paths import BACKUP_DIR
from ..receipts import format_receipt, money, currency_symbol
from .. import receipts
from ..theme import STYLESHEET
from .. import network
from ..scale_barcodes import decode_scale_barcode, parse_prefix_rules
from ..checkout_input import parse_quick_cash, parse_scan_entry
from .. import printing


class CheckoutScreen:
    """Mixed into MainWindow; uses its shared state and helpers."""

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
        self.search_button = self._tt(QPushButton(), "Find product (F3)")
        self.search_button.clicked.connect(self.open_product_search)
        scan_row.addWidget(self.scan_input, 1)
        scan_row.addWidget(self.scan_button)
        scan_row.addWidget(self.search_button)
        layout.addLayout(scan_row)
        # Scan problems are shown here instead of a pop-up, so the next scan is never blocked.
        self.scan_error = QLabel()
        self.scan_error.setObjectName("checkoutError")
        self.scan_error.setWordWrap(True)
        self.scan_error.setVisible(False)
        layout.addWidget(self.scan_error)
        self.shortcut_help = self._tt(QLabel(), "F1 scan · F2 quantity · F3 find · F4 exact cash · Del remove line · F8 hold · F9 resume · F12 pay · 12*barcode adds 12")
        self.shortcut_help.setObjectName("fieldLabel")
        self.shortcut_help.setWordWrap(True)
        layout.addWidget(self.shortcut_help)
        tools = QHBoxLayout()
        self.hold_sale_button = QPushButton()
        self.hold_sale_button.clicked.connect(self.hold_sale)
        self.resume_sale_button = QPushButton()
        self.resume_sale_button.clicked.connect(self.resume_sale)
        receipt_lookup = self._tt(QPushButton(), "Receipt lookup")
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
        payment.setFixedWidth(300)
        payment_layout = QVBoxLayout(payment)
        payment_layout.setContentsMargins(0, 0, 0, 14)
        payment_layout.setSpacing(8)
        # The fields scroll on small screens (e.g. 1366x768) instead of being squeezed;
        # cash received, the change and the Complete sale button below always stay visible.
        payment_scroll = QScrollArea()
        payment_scroll.setObjectName("paymentScroll")
        payment_scroll.setWidgetResizable(True)
        payment_scroll.setFrameShape(QFrame.NoFrame)
        payment_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        payment_fields = QWidget()
        payment_fields.setObjectName("paymentFields")
        payment_scroll.setWidget(payment_fields)
        payment_layout.addWidget(payment_scroll, 1)
        summary = QVBoxLayout(payment_fields)
        summary.setContentsMargins(18, 20, 18, 8)
        summary.setSpacing(9)
        self.payment_heading = QLabel()
        self.payment_heading.setObjectName("panelHeading")
        summary.addWidget(self.payment_heading)
        self.total_caption = QLabel()
        self.total_caption.setObjectName("fieldLabel")
        summary.addWidget(self.total_caption)
        self.total_label = QLabel(money(0))
        self.total_label.setObjectName("checkoutTotal")
        summary.addWidget(self.total_label)
        self.tax_total_label = QLabel()
        self.tax_total_label.setObjectName("fieldLabel")
        summary.addWidget(self.tax_total_label)
        summary.addSpacing(6)
        self.customer_label = QLabel()
        self.customer_label.setObjectName("fieldLabel")
        self.customer_combo = QComboBox()
        self.customer_combo.addItem(self.t("Walk-in customer"), None)
        self.customer_combo.currentIndexChanged.connect(self.customer_changed)
        summary.addWidget(self.customer_label)
        summary.addWidget(self.customer_combo)
        self.points_button = self._tt(QPushButton(), "Pay with points")
        self.points_button.setObjectName("secondary")
        self.points_button.clicked.connect(self.use_points)
        self.points_button.setVisible(False)
        summary.addWidget(self.points_button)
        self.points_status = QLabel()
        self.points_status.setObjectName("changeAmount")
        self.points_status.setWordWrap(True)
        self.points_status.setVisible(False)
        summary.addWidget(self.points_status)
        self.payment_label = QLabel()
        self.payment_label.setObjectName("fieldLabel")
        self.payment_combo = QComboBox()
        self.payment_combo.currentIndexChanged.connect(self.update_change)
        summary.addWidget(self.payment_label)
        summary.addWidget(self.payment_combo)
        coupon_row = QHBoxLayout()
        self.coupon_input = QLineEdit()
        self._tt(self.coupon_input, "Coupon code", "setPlaceholderText")
        self.coupon_input.returnPressed.connect(self.apply_coupon)
        apply_button = self._tt(QPushButton(), "Apply")
        apply_button.clicked.connect(self.apply_coupon)
        coupon_row.addWidget(self.coupon_input, 1)
        coupon_row.addWidget(apply_button)
        summary.addLayout(coupon_row)
        override_label = "Override selected price" if self.is_manager() else "Request price override"
        override_button = self._tt(QPushButton(), override_label)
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
        self.apply_currency_to_cash_box()
        self.cash_received.valueChanged.connect(self.update_change)
        self.quick_cash_row = QGridLayout()
        self.quick_cash_row.setSpacing(6)
        summary.addLayout(self.quick_cash_row)
        self.build_quick_cash_buttons()
        self.change_label = QLabel()
        self.change_label.setObjectName("changeAmount")
        # Pinned under the scrolling fields: the cashier always sees the cash taken and the change,
        # even after a loyalty payment makes the fields above taller than a small screen.
        cash_footer = QVBoxLayout()
        cash_footer.setContentsMargins(18, 4, 18, 4)
        cash_footer.setSpacing(6)
        cash_footer.addWidget(self.cash_received_label)
        cash_footer.addWidget(self.cash_received)
        cash_footer.addWidget(self.change_label)
        payment_layout.addLayout(cash_footer)
        self.complete_button = QPushButton()
        self.complete_button.setObjectName("primary")
        self.complete_button.setMinimumHeight(44)
        self.complete_button.clicked.connect(self.complete_sale)
        complete_row = QHBoxLayout()
        complete_row.setContentsMargins(18, 0, 18, 0)
        complete_row.addWidget(self.complete_button)
        payment_layout.addLayout(complete_row)
        columns.addWidget(payment)
        self.page_map["checkout"] = page
        self._install_checkout_shortcuts(page)

    def _install_checkout_shortcuts(self, page):
        """Keyboard-only checkout. Shortcuts work only while the Cash Register page is visible."""
        def focus_scan():
            self.scan_input.setFocus(); self.scan_input.selectAll()
        bindings = [("F1", focus_scan), ("F2", self.edit_selected_quantity), ("F3", self.open_product_search),
                    ("F4", self.set_exact_cash), ("F8", self.hold_sale), ("F9", self.resume_sale),
                    ("F12", self.complete_sale), ("Delete", self.remove_selected_line),
                    ("Escape", self.clear_scan_input)]
        self.checkout_shortcuts = []
        for key, handler in bindings:
            shortcut = QShortcut(QKeySequence(key), page)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(handler)
            self.checkout_shortcuts.append(shortcut)

    def build_quick_cash_buttons(self):
        while self.quick_cash_row.count():
            widget = self.quick_cash_row.takeAt(0).widget()
            if widget is not None:
                widget.deleteLater()
        try:
            amounts = parse_quick_cash(db.get_setting("quick_cash", "10,20,50,100"))
        except Exception:
            amounts = []
        exact = QPushButton(self.t("Exact (F4)"))
        exact.clicked.connect(self.set_exact_cash)
        buttons = [exact]
        for amount in amounts:
            button = QPushButton(money(amount))
            button.clicked.connect(lambda checked=False, value=amount: self.set_cash_received(value))
            buttons.append(button)
        for index, button in enumerate(buttons):
            button.setFocusPolicy(Qt.NoFocus)
            button.setMinimumHeight(36)
            button.setStyleSheet("padding:4px 2px;")
            self.quick_cash_row.addWidget(button, index // 2, index % 2)

    def apply_currency_to_cash_box(self):
        """Show the symbol where the store wants it: '$ 12.00' or '12.00 DH'."""
        if receipts.currency_after():
            self.cash_received.setPrefix(""); self.cash_received.setSuffix(" " + currency_symbol())
        else:
            self.cash_received.setSuffix(""); self.cash_received.setPrefix(currency_symbol() + " ")

    def set_cash_received(self, amount):
        self.payment_combo.setCurrentIndex(max(0, self.payment_combo.findData("Cash")))
        self.cash_received.setValue(float(amount))
        self.scan_input.setFocus()

    def set_exact_cash(self):
        if self.checkout_quote:
            self.set_cash_received(self.amount_due())

    # --- Loyalty points --------------------------------------------------------
    def points_value(self):
        return round(getattr(self, "points_to_redeem", 0) * getattr(self, "points_rate", 0), 2)

    def amount_due(self):
        """What the customer still pays in money after any loyalty points."""
        total = self.checkout_quote["total"] if self.checkout_quote else 0
        return round(max(0.0, total - self.points_value()), 2)

    def customer_changed(self):
        self.points_to_redeem = 0
        self.refresh_cart()

    def use_points(self):
        customer_id = self.customer_combo.currentData()
        if customer_id is None or not self.checkout_quote:
            return
        try:
            quote = db.loyalty_quote(customer_id, self.checkout_quote["total"])
        except Exception as exc:
            self.show_scan_error(str(exc)); return
        if quote["max_points"] <= 0:
            self.show_scan_error(self.t("This customer has no points to spend yet.")); return
        label = (f"{self.t('Points to spend')} ({quote['points']} {self.t('available')}, "
                 f"1 = {money(quote['point_value'])})")
        points, ok = QInputDialog.getInt(self, self.t("Pay with points"), label, quote["max_points"], 0, quote["max_points"], 10)
        if ok:
            self.points_to_redeem = points
            self.points_rate = quote["point_value"]
            self.refresh_cart()
        self.scan_input.setFocus()

    def update_points_display(self):
        customer_id = self.customer_combo.currentData()
        show = customer_id is not None and bool(self.cart)
        self.points_button.setVisible(show)
        if not show or not self.checkout_quote or self.points_value() > self.checkout_quote["total"] + 1e-9:
            self.points_to_redeem = 0
        points = getattr(self, "points_to_redeem", 0)
        self.points_status.setVisible(points > 0)
        if points:
            self.points_status.setText(f"{self.t('Paid with points')}: {points} = {money(self.points_value())} · "
                                       f"{self.t('Amount due')}: {money(self.amount_due())}")

    def clear_scan_input(self):
        self.scan_input.clear()
        self.show_scan_error("")
        self.scan_input.setFocus()

    def show_scan_error(self, message):
        self.scan_error.setText(message)
        self.scan_error.setVisible(bool(message))
        if message:
            QApplication.beep()

    def _selected_cart_index(self):
        row = self.cart_table.currentRow()
        if 0 <= row < len(self.cart):
            return row
        return len(self.cart) - 1 if self.cart else None

    def remove_selected_line(self):
        index = self._selected_cart_index()
        if index is not None:
            self.remove_cart_item(index)
        self.scan_input.setFocus()

    def edit_selected_quantity(self):
        index = self._selected_cart_index()
        if index is None:
            return
        item = self.cart[index]
        weighed = item.get("unit") == "kg" or item.get("base_unit") == "kg"
        quantity, ok = QInputDialog.getDouble(self, self.t("quantity"), item["name"], float(item["qty"]),
                                              0.001 if weighed else 1, float(item["stock"]), 3 if weighed else 0)
        if ok and quantity > 0 and quantity != item["qty"]:
            item["qty"] = quantity
            if item.get("override_approval"):
                self.clear_price_override(item)
            self.refresh_cart()
        self.scan_input.setFocus()

    def open_product_search(self, initial_text=""):
        """Find products by name or code, for items without a readable barcode."""
        dialog = QDialog(self)
        dialog.setWindowTitle(self.t("Find product"))
        dialog.resize(640, 460)
        layout = QVBoxLayout(dialog)
        query = QLineEdit(initial_text if isinstance(initial_text, str) else "")
        query.setPlaceholderText(self.t("Type part of the product name or barcode"))
        table = self._new_table(["Product", "Barcode", "Price", "Stock"])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        hint = QLabel(self.t("↑/↓ to choose, Enter to add, Esc to close"))
        hint.setObjectName("fieldLabel")
        layout.addWidget(query); layout.addWidget(table, 1); layout.addWidget(hint)
        results = []

        def search():
            results.clear()
            text = query.text().strip()
            if len(text) >= 2:
                try:
                    results.extend(db.search_products(text, True)[:50])
                except Exception as exc:
                    hint.setText(str(exc))
            table.setRowCount(len(results))
            for row, product in enumerate(results):
                for column, value in enumerate((product["name"], product["barcode"] or "", money(product["price"]), f"{float(product['stock']):g}")):
                    table.setItem(row, column, QTableWidgetItem(str(value)))
            if results:
                table.selectRow(0)

        def choose():
            row = table.currentRow()
            if 0 <= row < len(results):
                if self._add_to_cart(results[row], 1.0):
                    dialog.accept()

        def move(step):
            if results:
                table.selectRow(max(0, min(len(results) - 1, table.currentRow() + step)))

        query.textChanged.connect(lambda *_: search())
        query.returnPressed.connect(lambda: choose())
        table.itemDoubleClicked.connect(lambda *_: choose())
        for key, step in (("Down", 1), ("Up", -1)):
            shortcut = QShortcut(QKeySequence(key), query)
            shortcut.setContext(Qt.WidgetShortcut)
            shortcut.activated.connect(lambda step=step: move(step))
        search()
        dialog.exec()
        self.scan_input.setFocus()

    def apply_coupon(self):
        self.applied_coupon = self.coupon_input.text().strip()
        self.refresh_cart()
        self.scan_input.setFocus()

    def set_price_override(self):
        index = self.cart_table.currentRow()
        if not 0 <= index < len(self.cart):
            QMessageBox.information(self, self.t("Price override"), self.t("Select a cart line first."))
            return
        item = self.cart[index]
        value, ok = QInputDialog.getDouble(self, self.t("Price override"),
                                          "Unit price in USD (-1 removes the override)",
                                          item.get("override_price", item["price"]), -1, 999999999, 2)
        if not ok:
            return
        if value == -1:
            self.clear_price_override(item)
        elif value < 0:
            QMessageBox.warning(self, self.t("Price override"), self.t("Enter -1 or a nonnegative unit price."))
            return
        elif self.is_manager():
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
        dialog = SupervisorApprovalDialog(summary, self.t("Approve price"), self, request_reason=True)
        while dialog.exec() == QDialog.Accepted:
            try:
                return db.approve_price_override(self.current_user["username"], item["product_id"], item["qty"],
                                                 price, dialog.reason.text(), dialog.username.text(), dialog.password.text(),
                                                 regular_price=item["price"])
            except Exception as exc:
                dialog.password.clear()
                QMessageBox.warning(self, self.t("Supervisor approval"), str(exc))
        return None

    @staticmethod
    def clear_price_override(item):
        item.pop("override_price", None)
        item.pop("override_approval", None)


    def scan_barcode(self):
        try:
            requested_qty, code = parse_scan_entry(self.scan_input.text())
        except ValueError as exc:
            self.scan_input.clear(); self.show_scan_error(str(exc)); self.scan_input.setFocus(); return
        if not code:
            return
        self.scan_input.clear()
        try:
            product = db.find_product_by_barcode(code)
        except Exception as exc:
            self.show_scan_error(str(exc)); self.scan_input.setFocus(); return
        quantity = float(product.get("scan_factor", 1.0)) if product else 1.0
        package_unit = str(product.get("scan_unit_name", "") or "") if product and quantity != 1.0 else ""
        display_barcode = code
        measured_unit = ""
        if product is None and db.get_setting("scale_barcode_enabled", "1") == "1":
            try:
                decoded = decode_scale_barcode(code, db.get_setting("scale_barcode_prefixes", "20=weight,21=price"))
            except ValueError as exc:
                self.show_scan_error(str(exc)); self.scan_input.setFocus(); return
            if decoded:
                product = db.find_product_by_scale_code(decoded["plu"])
                if product:
                    measured_unit = "kg"
                    if decoded["kind"] == "weight":
                        quantity = float(decoded["quantity"])
                    else:
                        unit_price = float(product["price"])
                        if unit_price <= 0:
                            self.show_scan_error("This scale-priced product needs a selling price per kg greater than zero.")
                            self.scan_input.setFocus(); return
                        quantity = float(decoded["amount"]) / unit_price
                    display_barcode = f"{code} · scale"
        if not product:
            if not code.isdigit():
                # Typed a name instead of a barcode: open the search with that text.
                self.show_scan_error("")
                self.open_product_search(code)
                return
            self.show_scan_error(f"{self.t('product_not_found')} ({code})"); self.scan_input.setFocus(); return
        if requested_qty is not None:
            if measured_unit:
                self.show_scan_error("Weighed labels already contain the quantity; scan them without a * prefix.")
                self.scan_input.setFocus(); return
            quantity *= requested_qty
        self._add_to_cart(product, quantity, measured_unit=measured_unit, package_unit=package_unit,
                          display_barcode=display_barcode)
        self.scan_input.setFocus()

    def _add_to_cart(self, product, quantity, *, measured_unit="", package_unit="", display_barcode=None):
        """Add or increase a cart line. Returns False (with an inline message) when stock is insufficient."""
        if float(product["stock"]) <= 0:
            self.show_scan_error(f"{self.t('no_stock')} ({product['name']})"); return False
        existing = next((item for item in self.cart if item["product_id"] == product["id"] and item.get("unit", "") == measured_unit), None)
        new_total_qty = (existing["qty"] if existing else 0.0) + quantity
        if new_total_qty > float(product["stock"]) + 1e-9:
            self.show_scan_error(f"{self.t('no_stock')} ({product['name']}: {float(product['stock']):g} left)"); return False
        self.show_scan_error("")
        if existing:
            if existing.get("override_approval"):
                self.clear_price_override(existing)
            existing["qty"] = new_total_qty
            if measured_unit:
                existing["unit"] = measured_unit
                existing["barcode"] = display_barcode
            index = self.cart.index(existing)
        else:
            self.cart.append({"product_id": product["id"], "barcode": display_barcode or product["barcode"] or "", "name": product["name"],
                              "qty": quantity, "price": product["price"], "stock": product["stock"],
                              "unit": measured_unit, "base_unit": product.get("base_unit", "piece") if isinstance(product, dict) else product["base_unit"],
                              "package_unit": package_unit, "image_path": product["image_path"]})
            index = len(self.cart) - 1
        self.refresh_cart()
        self.cart_table.selectRow(index)
        return True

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
        self.update_points_display()
        # The big figure is what the customer still has to pay; points already used are shown just below it.
        self.total_label.setText("—" if self.cart and not self.checkout_quote else money(self.amount_due()))
        tax_total = self.checkout_quote.get("tax_total", 0) if self.checkout_quote else 0
        self.tax_total_label.setText(f"{self.t('incl_tax')} {money(tax_total)}" if tax_total else "")
        self.update_change()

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
        due = self.amount_due()
        if self.payment_combo.currentData() == "Cash":
            self.cash_received.setEnabled(True)
            change = max(0, self.cash_received.value() - due) if self.checkout_quote else 0
            self.change_label.setText(f"{self.t('change')}: {money(change)}")
        else:
            self.cash_received.setEnabled(False); self.change_label.setText(f"{self.t('change')}: {money(0)}")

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
        self.points_to_redeem = 0


    def complete_sale(self):
        if not self.cart:
            QMessageBox.information(self, self.t("app"), self.t("empty_cart")); return
        if not self.checkout_quote:
            self.refresh_cart()
            return
        method = self.payment_combo.currentData() or "Cash"
        due = self.amount_due()
        points = getattr(self, "points_to_redeem", 0)
        points_paid = self.points_value()
        tendered = self.cash_received.value() if method == "Cash" else due
        if method == "Cash" and tendered + 1e-9 < due:
            QMessageBox.warning(self, self.t("app"), self.t("insufficient_cash")); return
        cart_copy = [dict(x) for x in self.cart]
        try:
            customer_id = self.customer_combo.currentData()
            quoted_lines = self.checkout_quote["lines"]
            expected_lines = [line["line_total"] for line in quoted_lines]
            sale_id, total, change = db.create_sale(cart_copy, method, self.current_user["username"], tendered,
                                                   customer_id, self.applied_coupon, expected_lines, require_shift=True,
                                                   held_sale_id=self.current_held_id, held_revision=self.current_held_revision,
                                                   points_redeemed=points)
        except Exception as exc:
            self.refresh_cart()
            QMessageBox.warning(self, self.t("app"), str(exc))
            return
        receipt_items = [{**item, **quote} for item, quote in zip(cart_copy, quoted_lines)]
        receipt = self.build_receipt(sale_id, receipt_items, total, method, tendered, change, points, points_paid)
        self.clear_checkout()
        self.refresh_all()
        notes = []
        if method == "Cash" and printing.drawer_enabled():
            opened, message = printing.open_cash_drawer()
            if not opened:
                notes.append(message)
        printed = False
        if printing.auto_print() and printing.receipt_printer():
            try:
                printed = printing.print_text(receipt, self)
            except Exception as exc:
                notes.append(str(exc))
        if printed:
            change_text = f" · {self.t('change')}: {money(change)}" if method == "Cash" else ""
            self.offer_status.setText(f"Sale #{sale_id} printed{change_text}")
        else:
            ReceiptDialog(receipt, self.t, self).exec()
        if notes:
            self.show_scan_error(" ".join(notes))
        self.scan_input.setFocus()

    def build_receipt(self, sale_id, items, total, method, tendered, change, points=0, points_paid=0.0):
        sale = {
            "id": sale_id, "receipt_store": db.get_setting("store_name", "Retail POS"),
            "receipt_address": db.get_setting("store_address", ""), "receipt_tax_id": db.get_setting("tax_id", ""),
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "cashier": self.current_user["username"], "payment_method": method,
            "total": total, "amount_tendered": tendered, "change_due": change,
            "points_redeemed": points, "points_value": points_paid,
        }
        receipt_items = [{
            "product_name": item["name"], "quantity": item["qty"],
            "receipt_unit": item.get("receipt_unit", item.get("unit") or item.get("base_unit", "")),
            "unit_price": item["price"], "line_total": item["line_total"],
            "price_adjustment": item["adjustment"],
            "tax_rate": item.get("tax_rate", 0), "tax_amount": item.get("tax_amount", 0),
        } for item in items]
        return format_receipt(sale, receipt_items, self.t("receipt_title"), self.t("thank_you"),
                              width=printing.receipt_width())

    def open_receipt_lookup(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(self.t("Receipt lookup"))
        dialog.resize(860, 660)
        layout = QVBoxLayout(dialog)
        filters = QHBoxLayout()
        number = QLineEdit()
        number.setPlaceholderText(self.t("Receipt number"))
        number.setAccessibleName("Receipt number")
        use_date = QCheckBox(self.t("On date"))
        day = QDateEdit(QDate.currentDate())
        day.setCalendarPopup(True)
        day.setDisplayFormat("yyyy-MM-dd")
        day.setEnabled(False)
        use_date.toggled.connect(day.setEnabled)
        cashier = QLineEdit()
        cashier.setPlaceholderText(self.t("Cashier username"))
        cashier.setAccessibleName("Cashier username")
        payment = QComboBox()
        payment.setAccessibleName("Payment method")
        payment.addItem(self.t("All payments"), "")
        for method in ("Cash", "Card", "Other"):
            payment.addItem(method, method)
        search = QPushButton(self.t("Search"))
        search.setObjectName("primary")
        for field in (number, use_date, day):
            filters.addWidget(field)
        if self.is_manager():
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
        more = QPushButton(self.t("Load more"))
        duplicate = QPushButton(self.t("Print duplicate"))
        return_button = QPushButton(self.t("Process return" if self.is_manager() else "Request refund"))
        close_button = QPushButton(self.t("close"))
        actions.addWidget(more)
        actions.addStretch()
        actions.addWidget(duplicate)
        actions.addWidget(return_button)
        actions.addWidget(close_button)
        layout.addLayout(actions)

        scope = None if self.is_manager() else self.current_user["username"]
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
                    status.setText(self.t("Enter a positive receipt number."))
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
                                  self.t("thank_you"), duplicate=True, width=printing.receipt_width())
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

    # --- Customers, suppliers and purchasing --------------------------------
    def refresh_customer_selector(self):
        if not hasattr(self, "customer_combo"):
            return
        current = self.customer_combo.currentData()
        self.customer_combo.blockSignals(True)
        self.customer_combo.clear(); self.customer_combo.addItem(self.t("Walk-in customer"), None)
        try:
            for customer in db.list_customers():
                self.customer_combo.addItem(f"{customer['name']} · {customer['phone'] or 'no phone'} · {customer['points']} pts", customer["id"])
        except Exception:
            pass
        idx = self.customer_combo.findData(current)
        if idx >= 0: self.customer_combo.setCurrentIndex(idx)
        self.customer_combo.blockSignals(False)
