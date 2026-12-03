"""Products, promotions, inventory, stocktaking, expiry and barcode labels."""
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


class StockScreens:
    """Mixed into MainWindow; uses its shared state and helpers."""

    def _make_products(self):
        page = QWidget(); layout = QVBoxLayout(page)
        row = QHBoxLayout(); self.product_search = QLineEdit(); self.product_search.textChanged.connect(self.refresh_products)
        self.add_product_button = QPushButton(); self.add_product_button.setObjectName("primary"); self.add_product_button.clicked.connect(self.add_product)
        self.edit_product_button = QPushButton(); self.edit_product_button.setObjectName("secondary"); self.edit_product_button.clicked.connect(self.edit_product)
        self.deactivate_product_button = QPushButton(); self.deactivate_product_button.setObjectName("danger"); self.deactivate_product_button.clicked.connect(self.deactivate_product)
        row.addWidget(self.product_search, 1); row.addWidget(self.add_product_button); row.addWidget(self.edit_product_button); row.addWidget(self.deactivate_product_button)
        promotions_button = self._tt(QPushButton(), "Manage promotions")
        promotions_button.setObjectName("secondary")
        promotions_button.clicked.connect(self.manage_promotions)
        row.addWidget(promotions_button)
        layout.addLayout(row)
        self.product_table = self._new_table(["Photo", "Barcode", "Scale PLU", "Product", "Category", "Base unit", "Cost", "Price", "Stock"])
        product_header = self.product_table.horizontalHeader()
        for column in (1, 2, 4, 5, 6, 7, 8):
            product_header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        product_header.setSectionResizeMode(0, QHeaderView.Fixed)
        # Product names must stay readable on 1366-pixel screens: size the column to the names and
        # let the last column fill any spare width (the table scrolls sideways when needed).
        product_header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        product_header.setStretchLastSection(True)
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
        self.expiry_refresh_button = self._tt(QPushButton(), "Refresh"); self.expiry_refresh_button.setObjectName("secondary"); self.expiry_refresh_button.clicked.connect(self.refresh_expiry)
        self.expiry_writeoff_button = self._tt(QPushButton(), "Write off selected batch"); self.expiry_writeoff_button.setObjectName("danger"); self.expiry_writeoff_button.clicked.connect(self.writeoff_selected_batch)
        row.addWidget(self.expiry_window); row.addWidget(self.expiry_refresh_button); row.addWidget(self.expiry_writeoff_button); row.addStretch()
        layout.addLayout(row)
        self.expiry_table = self._new_table(["Product", "Barcode", "Batch", "Expiry date", "Days left", "Remaining qty"])
        layout.addWidget(self.expiry_table, 1); self.page_map["expiry"] = page

    def _make_labels(self):
        page = QWidget(); layout = QVBoxLayout(page); row = QHBoxLayout()
        self.label_search = QLineEdit(); self._tt(self.label_search, "Search products...", "setPlaceholderText"); self.label_search.textChanged.connect(self.refresh_labels)
        self.print_labels_button = self._tt(QPushButton(), "Print barcode labels"); self.print_labels_button.setObjectName("primary"); self.print_labels_button.clicked.connect(self.print_barcode_labels)
        row.addWidget(self.label_search, 1); row.addWidget(self.print_labels_button); layout.addLayout(row)
        self.label_table = self._new_table(["Barcode", "Product", "Price", "Stock"]); layout.addWidget(self.label_table, 1)
        self.page_map["labels"] = page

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
            QMessageBox.information(self, self.t("app"), self.t("Select a batch first.")); return
        batch_id = self.expiry_table.item(row, 0).data(Qt.UserRole)
        available = float(self.expiry_table.item(row, 5).text())
        quantity, ok = QInputDialog.getDouble(self, self.t("Write off batch"), f"Quantity to remove (available {available:g})", available, 0.001, available, 3)
        if not ok: return
        reason, ok = QInputDialog.getText(self, self.t("Write off batch"), self.t("Reason (expired / damaged / recalled)"))
        if not ok or not reason.strip(): return
        try: db.writeoff_batch(batch_id, quantity, reason.strip(), self.current_user["username"])
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_expiry(); self.refresh_dashboard(); self.refresh_inventory()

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
        if not product:
            dialog.tax_rate.setCurrentText(db.get_setting("default_tax_rate", "0") or "0")
        if dialog.exec() != QDialog.Accepted: return
        values = dialog.values()
        if not values["name"]:
            QMessageBox.warning(self, self.t("app"), self.t("Product name is required.")); return
        try:
            tax_rate = float(values["tax_rate"].replace(",", "."))
        except ValueError:
            QMessageBox.warning(self, self.t("app"), self.t("Enter the tax rate as a number, for example 20.")); return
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
            db.save_product(product_id, values["barcode"], values["name"], values["category"], values["cost_price"], values["price"], values["stock"], image_path, self.current_user["username"], values["scale_code"], values["base_unit"], tax_rate)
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
            selected, ok = QInputDialog.getItem(self, self.t("Promotions"), product["name"],
                                                ["Create promotion", *labels], 0, False)
            if not ok:
                return
            offer = offers[labels.index(selected)] if selected in labels else None
            if offer:
                action, ok = QInputDialog.getItem(self, self.t("Manage promotion"), selected,
                                                  ["Edit", "Deactivate"], 0, False)
                if not ok:
                    return
                if action == "Deactivate":
                    if QMessageBox.question(self, self.t("Promotions"), f"Deactivate {offer['name']}?") == QMessageBox.Yes:
                        db.deactivate_promotion(offer["id"], self.current_user["username"])
                        self.refresh_cart()
                    return
            dialog = PromotionDialog(product, offer, self)
            while dialog.exec() == QDialog.Accepted:
                try:
                    db.save_promotion(dialog.offer(), self.current_user["username"], offer["id"] if offer else None)
                except Exception as exc:
                    QMessageBox.warning(self, self.t("Promotions"), str(exc))
                else:
                    self.refresh_cart()
                    return
        except Exception as exc:
            QMessageBox.warning(self, self.t("Promotions"), str(exc))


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
            QMessageBox.information(self, self.t("app"), self.t("Select a product first.")); return
        if not product["barcode"]:
            QMessageBox.warning(self, self.t("app"), self.t("This product has no barcode. Add one before printing a label.")); return
        copies, ok = QInputDialog.getInt(self, self.t("Print barcode labels"), self.t("Number of labels"), 1, 1, 500)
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
            QMessageBox.warning(self, self.t("app"), self.t("Barcode label printing requires python-barcode. Reinstall the project requirements."))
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
            QMessageBox.warning(self, self.t("app"), self.t("Product or packaging barcode not found.")); return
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
            QMessageBox.warning(self, self.t("app"), self.t("Start or select a draft stocktake session first.")); return
        if not self.stocktake_product:
            QMessageBox.warning(self, self.t("app"), self.t("Scan or find a product first.")); return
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
        if QMessageBox.question(self, self.t("app"), self.t("Approve this stocktake and apply physical-count variances to inventory? Products must not have changed since their count."), QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes: return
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
        if QMessageBox.question(self, self.t("app"), self.t("Cancel this draft stocktake?"), QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes: return
        try: db.cancel_stocktake(sid, self.current_user["username"])
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_stocktake()

    def manage_package_units(self):
        if not self.require_admin(): return
        if not self.stocktake_product:
            QMessageBox.information(self, self.t("app"), self.t("Find a product first.")); return
        product_id = self.stocktake_product["product_id"]
        product = db.get_product(product_id)
        product_name = product["name"]
        from PySide6.QtWidgets import QDialog, QFormLayout, QTableWidget, QHeaderView
        dialog = QDialog(self); dialog.setWindowTitle(f"Packaging conversions · {product_name}"); dialog.resize(640, 440)
        layout = QVBoxLayout(dialog); table = self._new_table(["Unit", "Base units per package", "Package barcode"]); layout.addWidget(table, 1)
        form = QFormLayout(); name_input = QLineEdit(); name_input.setPlaceholderText(self.t("e.g. pack, carton, case"))
        factor_input = QDoubleSpinBox(); factor_input.setRange(0.000001, 1000000); factor_input.setDecimals(6); factor_input.setValue(6)
        barcode_input = QLineEdit(); barcode_input.setPlaceholderText(self.t("Optional unique carton/pack barcode"))
        form.addRow(self.t("Package name"), name_input); form.addRow(f"How many {product.get('base_unit','piece') if isinstance(product,dict) else product['base_unit']} per package", factor_input); form.addRow(self.t("Package barcode"), barcode_input); layout.addLayout(form)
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
        actions = QHBoxLayout(); add = QPushButton(self.t("Add / update unit")); add.setObjectName("primary"); add.clicked.connect(add_unit)
        remove = QPushButton(self.t("Remove selected unit")); remove.setObjectName("danger"); remove.clicked.connect(delete_unit)
        close = QPushButton(self.t("Close")); close.clicked.connect(dialog.accept)
        actions.addWidget(add); actions.addWidget(remove); actions.addStretch(); actions.addWidget(close); layout.addLayout(actions)
        reload_units(); dialog.exec()
