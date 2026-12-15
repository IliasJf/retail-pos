"""Delivery notes (bon de livraison): supervisors and administrators receive goods from the depot or a supplier."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import database as db
from ..receipts import money


class DeliveryScreen:
    def _make_delivery(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        form = QFormLayout()
        self.delivery_supplier = QComboBox()
        self.delivery_note_input = QLineEdit()
        self.delivery_note_input.setMaxLength(40)
        self.delivery_note_input.setPlaceholderText("BL-0001")
        form.addRow(self._tt(QLabel(), "Supplier"), self.delivery_supplier)
        form.addRow(self._tt(QLabel(), "Delivery note number"), self.delivery_note_input)
        layout.addLayout(form)
        scan_row = QHBoxLayout()
        self.delivery_scan_input = QLineEdit()
        self._tt(self.delivery_scan_input, "Scan a product, or type 12*code for 12 at once", "setPlaceholderText")
        self.delivery_scan_input.returnPressed.connect(self.delivery_scan)
        add = self._tt(QPushButton(), "Add")
        add.clicked.connect(self.delivery_scan)
        scan_row.addWidget(self.delivery_scan_input, 1)
        scan_row.addWidget(add)
        layout.addLayout(scan_row)
        self.delivery_message = QLabel()
        self.delivery_message.setObjectName("scanError")
        self.delivery_message.setWordWrap(True)
        layout.addWidget(self.delivery_message)
        self.delivery_lines = []
        self.delivery_table = self._new_table(["Barcode", "Product name", "Quantity", "Unit cost", "Line total", "Remove"])
        layout.addWidget(self.delivery_table, 2)
        bottom = QHBoxLayout()
        self.delivery_total = QLabel()
        self.delivery_total.setObjectName("fieldLabel")
        clear = self._tt(QPushButton(), "Clear")
        clear.clicked.connect(self.clear_delivery)
        confirm = self._tt(QPushButton(), "Confirm delivery")
        confirm.setObjectName("primary")
        confirm.clicked.connect(self.confirm_delivery)
        bottom.addWidget(self.delivery_total, 1)
        bottom.addWidget(clear)
        bottom.addWidget(confirm)
        layout.addLayout(bottom)
        layout.addWidget(self._tt(QLabel(), "Delivery notes received"))
        self.delivery_history = self._new_table(["Received", "Delivery note number", "Supplier", "Lines", "Total", "Received by"])
        layout.addWidget(self.delivery_history, 1)
        self.page_map["delivery"] = page

    def refresh_delivery(self):
        if not hasattr(self, "delivery_supplier"):
            return
        current = self.delivery_supplier.currentData()
        self.delivery_supplier.clear()
        try:
            suppliers = db.supplier_names()
            notes = db.list_delivery_notes()
        except Exception as exc:
            self.delivery_message.setText(str(exc))
            return
        for supplier in suppliers:
            self.delivery_supplier.addItem(supplier["name"], supplier["id"])
        if current is not None and self.delivery_supplier.findData(current) >= 0:
            self.delivery_supplier.setCurrentIndex(self.delivery_supplier.findData(current))
        self.delivery_message.setText("" if suppliers else self.t("Add a supplier in Suppliers first (administrator)."))
        self._fill_table(self.delivery_history, notes, lambda r: [
            str(r["received_at"])[:16], r["delivery_note"], r["supplier_name"], str(r["line_count"]), money(r["total"]), r["created_by"]])
        self.refresh_delivery_lines()

    def delivery_scan(self):
        entry = self.delivery_scan_input.text().strip()
        self.delivery_scan_input.clear()
        if not entry:
            return
        quantity, code = 1.0, entry
        if "*" in entry:
            count, code = entry.split("*", 1)
            try:
                quantity = float(count.replace(",", "."))
            except ValueError:
                quantity = 0
            code = code.strip()
            if quantity <= 0:
                self.delivery_message.setText(self.t("Type a quantity above zero before *, for example 12*code."))
                return
        product = db.find_product_by_barcode(code)
        if not product:
            self.delivery_message.setText(self.t("No product has the code {code}.").format(code=code))
            return
        self.delivery_message.clear()
        quantity *= float(product.get("scan_factor") or 1)  # a carton barcode counts the pieces inside
        for line in self.delivery_lines:
            if line["product_id"] == product["id"]:
                line["quantity"] += quantity
                break
        else:
            self.delivery_lines.append({"product_id": product["id"], "barcode": product["barcode"], "name": product["name"],
                                        "whole": (product.get("base_unit") or "piece") == "piece",
                                        "quantity": quantity, "unit_cost": float(product["cost_price"] or 0)})
        self.refresh_delivery_lines()

    def refresh_delivery_lines(self):
        table = self.delivery_table
        table.setRowCount(len(self.delivery_lines))
        total = 0.0
        for row, line in enumerate(self.delivery_lines):
            total += line["quantity"] * line["unit_cost"]
            for column, value in enumerate([line["barcode"], line["name"]]):
                table.setItem(row, column, QTableWidgetItem(value))
            quantity = QDoubleSpinBox()
            quantity.setRange(1 if line.get("whole") else 0.001, 1_000_000)
            quantity.setDecimals(0 if line.get("whole") else 3)  # pieces are whole; kg and litres keep grams
            quantity.setValue(line["quantity"])
            quantity.valueChanged.connect(lambda value, l=line: self._set_delivery_value(l, "quantity", value))
            cost = QDoubleSpinBox()
            cost.setRange(0, 1_000_000)
            cost.setDecimals(2)
            cost.setValue(line["unit_cost"])
            cost.valueChanged.connect(lambda value, l=line: self._set_delivery_value(l, "unit_cost", value))
            table.setCellWidget(row, 2, quantity)
            table.setCellWidget(row, 3, cost)
            table.setItem(row, 4, QTableWidgetItem(money(line["quantity"] * line["unit_cost"])))
            remove = QPushButton("×")
            remove.setObjectName("danger")
            remove.clicked.connect(lambda checked=False, l=line: self._remove_delivery_line(l))
            table.setCellWidget(row, 5, remove)
        self.delivery_total.setText(self.t("Delivery total: {total}").format(total=money(total)))

    def _set_delivery_value(self, line, field, value):
        line[field] = float(value)
        row = self.delivery_lines.index(line)
        self.delivery_table.setItem(row, 4, QTableWidgetItem(money(line["quantity"] * line["unit_cost"])))
        total = sum(l["quantity"] * l["unit_cost"] for l in self.delivery_lines)
        self.delivery_total.setText(self.t("Delivery total: {total}").format(total=money(total)))

    def _remove_delivery_line(self, line):
        self.delivery_lines.remove(line)
        self.refresh_delivery_lines()

    def clear_delivery(self):
        self.delivery_lines.clear()
        self.delivery_note_input.clear()
        self.delivery_message.clear()
        self.refresh_delivery_lines()

    def confirm_delivery(self):
        title = self.t("Delivery notes")
        supplier = self.delivery_supplier.currentData()
        note = self.delivery_note_input.text().strip()
        if supplier is None:
            QMessageBox.warning(self, title, self.t("Add a supplier in Suppliers first (administrator).")); return
        if not note:
            QMessageBox.warning(self, title, self.t("Enter the delivery note number.")); return
        if not self.delivery_lines:
            QMessageBox.warning(self, title, self.t("Scan the products on the delivery note first.")); return
        lines = [{"product_id": l["product_id"], "quantity": l["quantity"], "unit_cost": l["unit_cost"]} for l in self.delivery_lines]
        try:
            _, total = db.receive_purchase(supplier, lines, self.current_user["username"], delivery_note=note)
        except Exception as exc:
            QMessageBox.warning(self, title, self.t(str(exc)))  # lines are kept so nothing has to be scanned again
            return
        self.clear_delivery()
        self.refresh_delivery()
        self.delivery_message.setText(self.t("Delivery note {note} received: {total}.").format(note=note, total=money(total)))
