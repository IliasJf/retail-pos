"""Customers, suppliers, purchases, returns, reports, Z report and finance."""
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


class BusinessScreens:
    """Mixed into MainWindow; uses its shared state and helpers."""

    def _make_reports(self):
        page = QWidget(); layout = QVBoxLayout(page)
        row = QHBoxLayout(); self.export_button = QPushButton(); self.export_button.setObjectName("primary"); self.export_button.clicked.connect(self.export_sales)
        z_report_button = self._tt(QPushButton(), "End-of-day Z report")
        z_report_button.setObjectName("secondary")
        z_report_button.clicked.connect(self.open_z_report)
        receipt_lookup = self._tt(QPushButton(), "Receipt lookup")
        receipt_lookup.setObjectName("secondary")
        receipt_lookup.clicked.connect(self.open_receipt_lookup)
        row.addWidget(z_report_button); row.addWidget(receipt_lookup); row.addStretch(); row.addWidget(self.export_button); layout.addLayout(row)
        self.report_table = self._new_table(["Sale #", "Date", "Payment", "Amount", "Cashier"]); layout.addWidget(self.report_table, 1)
        self.page_map["reports"] = page

    def _make_customers(self):
        page = QWidget(); layout = QVBoxLayout(page); row = QHBoxLayout()
        self.customer_search = QLineEdit(); self.customer_search.textChanged.connect(self.refresh_customers)
        self.add_customer_button = self._tt(QPushButton(), "Add customer"); self.add_customer_button.setObjectName("primary"); self.add_customer_button.clicked.connect(self.add_customer)
        row.addWidget(self.customer_search, 1); row.addWidget(self.add_customer_button); layout.addLayout(row)
        self.customer_table = self._new_table(["Name", "Phone", "Email", "Loyalty points", "Created"]); layout.addWidget(self.customer_table, 1)
        self.page_map["customers"] = page

    def _make_suppliers(self):
        page = QWidget(); layout = QVBoxLayout(page); row = QHBoxLayout()
        self.add_supplier_button = self._tt(QPushButton(), "Add supplier"); self.add_supplier_button.setObjectName("primary"); self.add_supplier_button.clicked.connect(self.add_supplier)
        self.supplier_purchase_button = self._tt(QPushButton(), "Receive purchase"); self.supplier_purchase_button.setObjectName("secondary"); self.supplier_purchase_button.clicked.connect(self.receive_purchase)
        self.supplier_payment_button = self._tt(QPushButton(), "Record supplier payment"); self.supplier_payment_button.setObjectName("secondary"); self.supplier_payment_button.clicked.connect(self.record_supplier_payment)
        row.addWidget(self.add_supplier_button); row.addWidget(self.supplier_purchase_button); row.addWidget(self.supplier_payment_button); row.addStretch(); layout.addLayout(row)
        self.supplier_table = self._new_table(["Supplier", "Contact", "Phone", "Email", "Address", "Outstanding balance"]); layout.addWidget(self.supplier_table, 1)
        self.page_map["suppliers"] = page

    def _make_purchases(self):
        page = QWidget(); layout = QVBoxLayout(page); row = QHBoxLayout()
        self.new_purchase_button = self._tt(QPushButton(), "Receive new purchase"); self.new_purchase_button.setObjectName("primary"); self.new_purchase_button.clicked.connect(self.receive_purchase)
        row.addWidget(self.new_purchase_button); row.addStretch(); layout.addLayout(row)
        self.purchase_table = self._new_table(["Purchase #", "Date", "Supplier", "Total", "Paid", "Outstanding", "Received by"]); layout.addWidget(self.purchase_table, 1)
        self.page_map["purchases"] = page

    def _make_returns(self):
        page = QWidget(); layout = QVBoxLayout(page); row = QHBoxLayout()
        self.process_return_button = self._tt(QPushButton(), "Process return / refund"); self.process_return_button.setObjectName("primary"); self.process_return_button.clicked.connect(lambda: self.process_return_dialog())
        row.addWidget(self.process_return_button); row.addStretch(); layout.addLayout(row)
        self.return_table = self._new_table(["Return #", "Sale #", "Date", "Cashier", "Refund", "Method", "Reason"]); layout.addWidget(self.return_table, 1)
        self.page_map["returns"] = page

    def _make_finance(self):
        page = QWidget(); layout = QVBoxLayout(page)
        date_row = QHBoxLayout(); self.finance_start = QDateEdit(QDate.currentDate().addDays(-30)); self.finance_start.setCalendarPopup(True)
        self.finance_end = QDateEdit(QDate.currentDate()); self.finance_end.setCalendarPopup(True)
        self.finance_refresh_button = self._tt(QPushButton(), "Refresh report"); self.finance_refresh_button.setObjectName("primary"); self.finance_refresh_button.clicked.connect(self.refresh_finance)
        self.add_expense_button = self._tt(QPushButton(), "Add expense"); self.add_expense_button.setObjectName("secondary"); self.add_expense_button.clicked.connect(self.add_expense)
        date_row.addWidget(self._tt(QLabel(), "From")); date_row.addWidget(self.finance_start); date_row.addWidget(self._tt(QLabel(), "To")); date_row.addWidget(self.finance_end); date_row.addWidget(self.finance_refresh_button); date_row.addWidget(self.add_expense_button); date_row.addStretch(); layout.addLayout(date_row)
        self.finance_summary_label = QLabel(); self.finance_summary_label.setWordWrap(True); self.finance_summary_label.setStyleSheet("background:white;border:1px solid #e5eaf1;border-radius:10px;padding:18px;font-size:15px")
        layout.addWidget(self.finance_summary_label)
        self.expense_table = self._new_table(["Date", "Category", "Description", "Amount", "Entered by"]); layout.addWidget(self.expense_table, 1)
        self.page_map["finance"] = page

    def open_z_report(self):
        if not self.require_manager():
            return
        try:
            initial = db.get_z_report()
        except Exception as exc:
            QMessageBox.warning(self, self.t("Z report"), str(exc))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(self.t("End-of-day Z report"))
        dialog.resize(700, 620)
        layout = QVBoxLayout(dialog)
        date_row = QHBoxLayout()
        day = QDateEdit(QDate.fromString(initial["business_date"], Qt.ISODate))
        day.setCalendarPopup(True)
        day.setDisplayFormat("yyyy-MM-dd")
        day.setMaximumDate(day.date())
        date_row.addWidget(QLabel(self.t("Business date")))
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
        finalize = QPushButton(self.t("Close business day"))
        finalize.setObjectName("primary")
        print_button = QPushButton(self.t("Print saved report"))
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
            if QMessageBox.question(dialog, self.t("Close business day"), message) != QMessageBox.Yes:
                return
            try:
                report = db.close_business_day(selected, self.current_user["username"])
            except Exception as exc:
                QMessageBox.warning(dialog, self.t("Z report"), str(exc))
                reload_report()
                return
            render()

        def print_report():
            receipt = ReceiptDialog(preview.toPlainText(), self.t, dialog)
            receipt.setWindowTitle(self.t("Print Z report"))
            receipt.print_button.setText(self.t("Print report"))
            receipt.resize(700, 620)
            receipt.exec()

        refresh_button = QPushButton(self.t("Refresh"))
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
        if report.get("taxes"):
            lines.extend(["", "TAX (TVA) BY RATE"])
            for tax in report["taxes"]:
                lines.append(f"{tax['rate']:g}%  Sales tax {money(tax['sales_tax'])}  "
                             f"Refunded {money(tax['refund_tax'])}  Net {money(tax['net_tax'])}")
            lines.append(f"Total tax collected  {money(report.get('tax_total', 0))}")
        lines.extend(["", "CASH MOVEMENTS FOR THE DAY",
                      f"Cash in {money(report['cash_in'])}  |  Cash out {money(report['cash_out'])}",
                      f"Drawer opened with no sale: {report.get('drawer_opens', 0)}",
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
        if not self.is_manager() or not hasattr(self, "report_table"): return
        rows = db.list_sales()
        self._fill_table(self.report_table, rows, lambda r: [r["id"], r["created_at"], r["payment_method"], money(r["total"]), r["cashier"]])

    def export_sales(self):
        if not self.require_manager(): return
        path, _ = QFileDialog.getSaveFileName(self, self.t("export_csv"), "sales_report.csv", "CSV files (*.csv)")
        if not path: return
        rows = db.list_sales()
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file); writer.writerow(["Sale ID", "Date", "Payment", "Total USD", "Cashier", "Cash received", "Change"])
                writer.writerows([[r["id"], r["created_at"], r["payment_method"], r["total"], r["cashier"], r["amount_tendered"], r["change_due"]] for r in rows])
        except OSError as exc: QMessageBox.warning(self, self.t("app"), str(exc))

    def refresh_customers(self):
        if not self.is_admin() or not hasattr(self, "customer_table"):
            return
        rows = db.list_customers(self.customer_search.text().strip())
        self._fill_table(self.customer_table, rows, lambda r: [r["name"], r["phone"], r["email"], r["points"], r["created_at"]])
        self.refresh_customer_selector()

    def add_customer(self):
        if not self.require_admin(): return
        name, ok = QInputDialog.getText(self, self.t("New customer"), self.t("Customer name"))
        if not ok: return
        phone, ok = QInputDialog.getText(self, self.t("New customer"), self.t("Phone number"))
        if not ok: return
        email, ok = QInputDialog.getText(self, self.t("New customer"), self.t("Email (optional)"))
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
        name, ok = QInputDialog.getText(self, self.t("New supplier"), self.t("Supplier name"))
        if not ok: return
        contact, ok = QInputDialog.getText(self, self.t("New supplier"), self.t("Contact person (optional)"))
        if not ok: return
        phone, ok = QInputDialog.getText(self, self.t("New supplier"), self.t("Phone"))
        if not ok: return
        email, ok = QInputDialog.getText(self, self.t("New supplier"), self.t("Email"))
        if not ok: return
        address, ok = QInputDialog.getText(self, self.t("New supplier"), self.t("Address"))
        if not ok: return
        try: db.create_supplier(name, contact, phone, email, address)
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_suppliers()

    def record_supplier_payment(self):
        if not self.require_admin(): return
        suppliers = db.list_suppliers()
        outstanding = [x for x in suppliers if float(x["balance"]) > 0]
        if not outstanding:
            QMessageBox.information(self, self.t("app"), self.t("No supplier balances are outstanding.")); return
        options = [f"{x['name']} · balance {money(x['balance'])}" for x in outstanding]
        choice, ok = QInputDialog.getItem(self, self.t("Supplier payment"), self.t("Select supplier"), options, 0, False)
        if not ok: return
        supplier = outstanding[options.index(choice)]
        amount, ok = QInputDialog.getDouble(self, self.t("Supplier payment"), f"Payment amount ({currency_symbol()})", float(supplier["balance"]), 0.01, float(supplier["balance"]), 2)
        if not ok: return
        note, ok = QInputDialog.getText(self, self.t("Supplier payment"), self.t("Reference / note"))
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
            QMessageBox.information(self, self.t("app"), self.t("Add a supplier before receiving a purchase."))
            self.add_supplier(); suppliers = db.list_suppliers()
            if not suppliers: return
        options = [f"{x['name']} · {x['phone']}" for x in suppliers]
        choice, ok = QInputDialog.getItem(self, self.t("Receive purchase"), self.t("Supplier"), options, 0, False)
        if not ok: return
        supplier = suppliers[options.index(choice)]
        lines = []
        while True:
            barcode, ok = QInputDialog.getText(self, self.t("Receive purchase"), self.t("Scan or enter product barcode"))
            if not ok: return
            product = db.find_product_by_barcode(barcode.strip())
            if not product:
                QMessageBox.warning(self, self.t("app"), f"Product not found: {barcode}. Add it in Products first.")
                continue
            package_units = db.list_product_units(product["id"])
            selected_unit = None
            if package_units:
                unit_options = [f"{product.get('base_unit', 'piece')} (base unit ×1)"] + [f"{u['unit_name']} (×{float(u['conversion_factor']):g})" for u in package_units]
                unit_choice, ok = QInputDialog.getItem(self, self.t("Receive purchase"), self.t("Purchase unit"), unit_options, 0, False)
                if not ok: return
                if unit_options.index(unit_choice) > 0: selected_unit = package_units[unit_options.index(unit_choice)-1]
            unit_name = selected_unit["unit_name"] if selected_unit else product.get("base_unit", "piece")
            qty, ok = QInputDialog.getDouble(self, self.t("Receive purchase"), f"Quantity ({unit_name}) for {product['name']}", 1, 0.001, 1000000, 3)
            if not ok: return
            cost, ok = QInputDialog.getDouble(self, self.t("Receive purchase"), f"Purchase cost per {unit_name} for {product['name']} ({currency_symbol()})", float(product["cost_price"]) * (float(selected_unit["conversion_factor"]) if selected_unit else 1), 0, 10000000, 2)
            if not ok: return
            batch_number, ok = QInputDialog.getText(self, self.t("Receive purchase"), f"Batch / lot number for {product['name']} (optional)")
            if not ok: return
            expiry_date, ok = QInputDialog.getText(self, self.t("Receive purchase"), f"Expiry date for {product['name']} (YYYY-MM-DD, leave blank if not applicable)")
            if not ok: return
            if expiry_date.strip():
                try: datetime.strptime(expiry_date.strip(), "%Y-%m-%d")
                except ValueError:
                    QMessageBox.warning(self, self.t("app"), self.t("Expiry date must use YYYY-MM-DD.")); return
            lines.append({"product_id": product["id"], "quantity": qty, "unit_cost": cost,
                          "unit_id": int(selected_unit["id"]) if selected_unit else None,
                          "unit_name": unit_name, "batch_number": batch_number.strip(), "expiry_date": expiry_date.strip() or None})
            again = QMessageBox.question(self, self.t("Receive purchase"), self.t("Add another product line?"), QMessageBox.Yes | QMessageBox.No)
            if again != QMessageBox.Yes: break
        paid, ok = QInputDialog.getDouble(self, self.t("Receive purchase"), f"Amount paid to supplier now ({currency_symbol()})", 0, 0, 1000000000, 2)
        if not ok: return
        try:
            purchase_id, total = db.receive_purchase(supplier["id"], lines, self.current_user["username"], paid_amount=paid)
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), str(exc)); return
        QMessageBox.information(self, self.t("app"), f"Purchase #{purchase_id} received. Total: {money(total)}\nStock and product costs updated.")
        self.refresh_all()

    # --- Returns and refunds -------------------------------------------------
    def refresh_returns(self):
        if not self.is_manager() or not hasattr(self, "return_table"): return
        rows = db.list_returns()
        self._fill_table(self.return_table, rows, lambda r: [f"#{r['id']}", f"#{r['sale_id']}", r["created_at"], r["cashier"], money(r["refund_total"]), r["refund_method"], r["reason"]])

    def process_return_dialog(self, sale_id=None, *, parent=None):
        is_admin = self.is_manager()  # administrators and supervisors process returns directly
        if not is_admin and sale_id is None:
            return
        parent = parent or self
        cashier = self.current_user["username"]
        scope = None if is_admin else cashier
        if sale_id is None:
            sale_id, ok = QInputDialog.getInt(parent, self.t("Process return"), self.t("Original sale number"), 1, 1, 999999999)
            if not ok:
                return
        try:
            sale, items = db.sale_detail(sale_id, cashier_scope=scope)
        except Exception as exc:
            QMessageBox.warning(parent, self.t("app"), str(exc))
            return
        if not sale:
            QMessageBox.warning(parent, self.t("app"), self.t("Sale number not found.")); return
        eligible = [x for x in items if float(x["quantity"])-float(x["returned_qty"]) > 1e-9]
        if not eligible:
            QMessageBox.information(parent, self.t("app"), self.t("All quantities on this sale have already been returned.")); return
        options = [f"Line #{x['id']} · {x['product_name']} · sold {x['quantity']:g} · already returned {x['returned_qty']:g} · line paid {money(x['line_total'])}" for x in eligible]
        choice, ok = QInputDialog.getItem(parent, self.t("Process return"), self.t("Select returned product"), options, 0, False)
        if not ok: return
        item = eligible[options.index(choice)]; remaining = float(item["quantity"])-float(item["returned_qty"])
        qty, ok = QInputDialog.getDouble(parent, self.t("Process return"), f"Quantity to return (max {remaining:g})", 1, 0.001, remaining, 3)
        if not ok: return
        restock = QMessageBox.question(parent, self.t("Restock item?"), self.t("Is the returned item suitable to put back into inventory?"), QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes
        reason, ok = QInputDialog.getText(parent, self.t("Process return"), self.t("Reason for return"))
        if not ok: return
        methods = ["Cash", "Card", "Other"]
        original_method = sale["payment_method"]
        default_method = methods.index(original_method) if original_method in methods else 0
        method, ok = QInputDialog.getItem(parent, self.t("Refund method"), self.t("Refund using"), methods, default_method, False)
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
                approval = SupervisorApprovalDialog(summary, self.t("Approve and record refund"), parent)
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
            self.finance_summary_label.setText(self.t("Start date must be before end date.")); return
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
        category, ok = QInputDialog.getText(self, self.t("Add expense"), self.t("Expense category (rent, utilities, delivery, etc.)"))
        if not ok: return
        description, ok = QInputDialog.getText(self, self.t("Add expense"), self.t("Description"))
        if not ok: return
        amount, ok = QInputDialog.getDouble(self, self.t("Add expense"), f"Amount ({currency_symbol()})", 0, 0.01, 999999999, 2)
        if not ok: return
        try: db.add_expense(category, description, amount, self.current_user["username"])
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        self.refresh_finance()
