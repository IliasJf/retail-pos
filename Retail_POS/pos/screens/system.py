"""Users, settings, backups and the activity log."""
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
from ..checkout_input import parse_quick_cash
from .. import printing


class SystemScreens:
    """Mixed into MainWindow; uses its shared state and helpers."""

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
        change_password_button = self._tt(QPushButton(), "Change my password")
        change_password_button.setObjectName("secondary")
        change_password_button.clicked.connect(self.change_own_password)
        form.addRow(change_password_button)
        # This register's name, touch mode, receipt printer and cash drawer are saved on this computer only.
        self.till_name_input = QLineEdit(self.till_name())
        self.till_name_input.setMaxLength(40)
        self.touch_mode_checkbox = self._tt(QCheckBox(), "Touch screen: number pad and large buttons on the register")
        self.touch_mode_checkbox.setChecked(self.touch_mode_enabled())
        self.customer_display_combo = QComboBox()
        self.fill_customer_display_choices()
        self.printer_box = QComboBox(); self.printer_box.addItem("", "")
        self._tt(self.printer_box, "Ask every time (print dialog)", ("setItemText", 0))
        for name in printing.available_printers():
            self.printer_box.addItem(name, name)
        saved_printer = printing.receipt_printer()
        if saved_printer and self.printer_box.findData(saved_printer) < 0:
            self.printer_box.addItem(f"{saved_printer} (not found)", saved_printer)
        self.printer_box.setCurrentIndex(max(0, self.printer_box.findData(saved_printer)))
        self.receipt_width_box = QComboBox()
        for index, (label, width) in enumerate(printing.WIDTHS.items()):
            self.receipt_width_box.addItem(label, width)
            self._tt(self.receipt_width_box, label, ("setItemText", index))
        self.receipt_width_box.setCurrentIndex(max(0, self.receipt_width_box.findData(printing.receipt_width())))
        self.auto_print_checkbox = self._tt(QCheckBox(), "Print the receipt automatically after each sale")
        self.auto_print_checkbox.setChecked(printing.auto_print())
        self.drawer_checkbox = self._tt(QCheckBox(), "Open the cash drawer on cash sales (drawer connected to the receipt printer)")
        self.drawer_checkbox.setChecked(printing.drawer_enabled())
        save_printer = self._tt(QPushButton(), "Save this register's settings"); save_printer.setObjectName("secondary")
        save_printer.clicked.connect(self.save_printer_settings)
        test_drawer = self._tt(QPushButton(), "Test cash drawer"); test_drawer.clicked.connect(self.test_cash_drawer)
        form.addRow(self._tt(QLabel(), "This register"))
        form.addRow(self._tt(QLabel(), "Name of this till"), self.till_name_input)
        form.addRow(self.touch_mode_checkbox)
        form.addRow(self._tt(QLabel(), "Customer display"), self.customer_display_combo)
        form.addRow(self._tt(QLabel(), "Receipt printer"), self.printer_box)
        form.addRow(self._tt(QLabel(), "Paper width"), self.receipt_width_box)
        form.addRow(self.auto_print_checkbox)
        form.addRow(self.drawer_checkbox)
        form.addRow(save_printer)
        form.addRow(test_drawer)
        self.page_map["settings"] = page
        if not self.is_admin():
            return
        self.store_name_input = QLineEdit(); self.threshold_input = QSpinBox(); self.threshold_input.setRange(0, 999999)
        self.server_url_input = QLineEdit(); self._tt(self.server_url_input, "Example: http://192.168.1.10:8000", "setPlaceholderText")
        self.auto_backup_checkbox = self._tt(QCheckBox(), "Enable database backups at startup and day close")
        self.scale_barcode_checkbox = self._tt(QCheckBox(), "Enable variable-weight / scale barcodes")
        self._tt(self.scale_barcode_checkbox, "Read scale-printed EAN-13 labels using the configured local prefix/data layout.", "setToolTip")
        self.scale_prefixes_input = QLineEdit("20=weight,21=price")
        self._tt(self.scale_prefixes_input, "EAN-13 examples: 20=weight (encoded grams), 21=price (encoded cents). Format: 20=weight,21=price", "setToolTip")
        self.save_settings_button = QPushButton(); self.save_settings_button.setObjectName("primary"); self.save_settings_button.clicked.connect(self.save_settings)
        self.backup_button = QPushButton(); self.backup_button.setObjectName("secondary"); self.backup_button.clicked.connect(self.backup_db)
        self.restore_button = self._tt(QPushButton(), "Restore backup"); self.restore_button.setObjectName("secondary"); self.restore_button.clicked.connect(self.restore_db)
        self.backup_status_label = QLabel()
        self.backup_status_label.setTextFormat(Qt.PlainText)
        self.backup_status_label.setWordWrap(True)
        self.verify_backup_button = self._tt(QPushButton(), "Back up and verify now")
        self.verify_backup_button.setObjectName("secondary")
        self.verify_backup_button.clicked.connect(self.run_verified_backup)
        form.addRow(self._tt(QLabel(), "Store name"), self.store_name_input); form.addRow(self._tt(QLabel(), "Low stock threshold"), self.threshold_input)
        # Store identity, tax and currency (shared by every register).
        self.store_address_input = QLineEdit(); self._tt(self.store_address_input, "Printed under the store name on receipts", "setPlaceholderText")
        self.tax_id_input = QLineEdit(); self._tt(self.tax_id_input, "Example: ICE 001234567000089", "setPlaceholderText")
        self.currency_code_input = QLineEdit(); self.currency_code_input.setMaxLength(3); self._tt(self.currency_code_input, "MAD, USD, EUR…", "setPlaceholderText")
        self.currency_symbol_input = QLineEdit(); self.currency_symbol_input.setMaxLength(5); self._tt(self.currency_symbol_input, "DH, $, €", "setPlaceholderText")
        self.currency_after_checkbox = self._tt(QCheckBox(), "Show the symbol after the amount (12.50 DH)")
        self.default_tax_input = QComboBox(); self.default_tax_input.setEditable(True); self.default_tax_input.addItems(["0", "7", "10", "14", "20"])
        self.quick_cash_input = QLineEdit(); self._tt(self.quick_cash_input, "Example: 20,50,100,200", "setPlaceholderText")
        form.addRow(self._tt(QLabel(), "Receipt, tax and currency"))
        form.addRow(self._tt(QLabel(), "Store address"), self.store_address_input)
        form.addRow(self._tt(QLabel(), "Tax ID (ICE)"), self.tax_id_input)
        form.addRow(self._tt(QLabel(), "Currency code"), self.currency_code_input)
        form.addRow(self._tt(QLabel(), "Currency symbol"), self.currency_symbol_input)
        form.addRow(self.currency_after_checkbox)
        form.addRow(self._tt(QLabel(), "Default tax rate for new products (%)"), self.default_tax_input)
        form.addRow(self._tt(QLabel(), "Quick cash buttons"), self.quick_cash_input)
        self.point_value_input = QDoubleSpinBox(); self.point_value_input.setRange(0.001, 1000); self.point_value_input.setDecimals(3)
        self._tt(self.point_value_input, "Customers earn 1 point per whole amount paid; this is what 1 point is worth when they spend it.", "setToolTip")
        form.addRow(self._tt(QLabel(), "Value of 1 loyalty point"), self.point_value_input)
        form.addRow(self._tt(QLabel(), "Central server URL (optional)"), self.server_url_input)
        connection_help = self._tt(QLabel(), "Leave blank for this PC's local database. Set the host URL on cashier PCs and restart.")
        connection_help.setWordWrap(True)
        form.addRow(connection_help)
        form.addRow(self.auto_backup_checkbox)
        form.addRow(self.backup_status_label)
        form.addRow(self.verify_backup_button)
        form.addRow(self.scale_barcode_checkbox)
        form.addRow(self._tt(QLabel(), "Scale barcode prefixes"), self.scale_prefixes_input)
        scale_help = self._tt(QLabel(), "Example local layout only: EAN-13 = 2-digit prefix + 5-digit PLU + 5-digit value + check digit. Weight value is grams; price value is cents. Your scale and local GS1 rules may use a different layout.")
        scale_help.setWordWrap(True)
        form.addRow(scale_help)
        form.addRow(self.save_settings_button); form.addRow(self.backup_button); form.addRow(self.restore_button)
        self.page_map["settings"] = page

    def change_own_password(self):
        if ChangePasswordDialog(self.current_user["username"], parent=self).exec() == ChangePasswordDialog.Accepted:
            QMessageBox.information(self, self.t("app"), self.t("Your password was changed."))

    def _make_activity(self):
        page = QWidget(); layout = QVBoxLayout(page)
        self.activity_table = self._new_table(["Date", "User", "Action", "Details"]); layout.addWidget(self.activity_table, 1)
        self.page_map["activity"] = page

    def refresh_users(self):
        if not self.is_admin(): return
        rows = db.list_users(); self.user_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            values = [row["username"], self.role_label(row["role"]), self.t("active") if row["active"] else self.t("inactive"), row["created_at"]]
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
            QMessageBox.warning(self, self.t("app"), self.t("You cannot disable the account currently in use.")); return
        db.set_user_active(user["id"], not bool(user["active"])); self.refresh_users()

    def reset_user_password(self):
        if not self.require_admin(): return
        user = self._selected_user()
        if not user: QMessageBox.information(self, self.t("app"), self.t("select_product")); return
        password, ok = QInputDialog.getText(self, self.t("reset_password"), self.t("password"))
        if not ok: return
        try: db.reset_user_password(user["id"], password)
        except Exception as exc: QMessageBox.warning(self, self.t("app"), str(exc)); return
        QMessageBox.information(self, self.t("app"), self.t("Password updated."))

    def fill_customer_display_choices(self):
        """Off, a normal window (to try it on one screen), and each connected monitor."""
        from PySide6.QtGui import QGuiApplication
        box = self.customer_display_combo
        box.clear()
        box.addItem(self.t("Off"), "off")
        box.addItem(self.t("In a window (to try it)"), "window")
        for index, screen in enumerate(QGuiApplication.screens()):
            size = screen.geometry()
            box.addItem(self.t("Full screen on monitor {n}").format(n=index + 1) + f" ({screen.name()}, {size.width()}×{size.height()})",
                        f"screen:{index}")
        current = str(network.get_local_preference("customer_display", "off") or "off")
        box.setCurrentIndex(max(0, box.findData(current)))

    def apply_customer_display(self):
        if getattr(self, "customer_display", None) is not None:
            self.customer_display.close()
            self.customer_display.deleteLater()
        self._make_customer_display()
        choice = self.customer_display_combo.currentData()
        if choice not in (None, "off") and self.customer_display is None:
            QMessageBox.warning(self, self.t("Customer display"), self.t("That monitor is not connected. The till works without the customer display."))

    def save_printer_settings(self):
        network.set_local_preference("till_name", self.till_name_input.text().strip())
        network.set_local_preference("touch_mode", self.touch_mode_checkbox.isChecked())
        network.set_local_preference("customer_display", self.customer_display_combo.currentData() or "off")
        self.apply_customer_display()
        self.apply_touch_mode()
        self.refresh_till_status()
        printing.save_preferences(self.printer_box.currentData(), self.receipt_width_box.currentData(),
                                  self.auto_print_checkbox.isChecked(), self.drawer_checkbox.isChecked())
        if self.auto_print_checkbox.isChecked() and not self.printer_box.currentData():
            QMessageBox.information(self, self.t("app"), self.t("Printer settings saved. Choose a printer to print without the dialog."))
        else:
            QMessageBox.information(self, self.t("app"), self.t("Printer settings saved for this computer."))

    def test_cash_drawer(self):
        opened, message = printing.open_cash_drawer(self.printer_box.currentData())
        if opened:
            QMessageBox.information(self, self.t("app"), self.t("Drawer command sent."))
        else:
            QMessageBox.warning(self, self.t("app"), message)

    def save_settings(self):
        if not self.require_admin(): return
        db.set_setting("store_name", self.store_name_input.text().strip() or "Retail POS")
        try:
            default_tax = float(self.default_tax_input.currentText().strip().rstrip("%").replace(",", ".") or 0)
            if not 0 <= default_tax < 100:
                raise ValueError
            quick_cash = parse_quick_cash(self.quick_cash_input.text())
            point_value = round(self.point_value_input.value(), 3)
            if point_value <= 0:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, self.t("app"), self.t("Enter a default tax rate from 0 to 99 and quick cash amounts like 20,50,100.")); return
        db.set_setting("store_address", self.store_address_input.text().strip())
        db.set_setting("tax_id", self.tax_id_input.text().strip())
        db.set_setting("currency", (self.currency_code_input.text().strip() or "USD").upper())
        db.set_setting("currency_symbol", self.currency_symbol_input.text().strip() or "$")
        db.set_setting("currency_symbol_after", "1" if self.currency_after_checkbox.isChecked() else "0")
        db.set_setting("default_tax_rate", f"{default_tax:g}")
        db.set_setting("quick_cash", ",".join(f"{amount:g}" for amount in quick_cash))
        db.set_setting("loyalty_point_value", f"{point_value:g}")
        self.apply_currency()
        self.build_quick_cash_buttons()
        self.apply_currency_to_cash_box()
        self.refresh_cart()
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
                QMessageBox.information(self, self.t("app"), self.t("Local database selected. Restart the POS to apply the change."))
            return
        QMessageBox.information(self, self.t("app"), self.t("Settings saved.")); self.refresh_dashboard()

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
            QMessageBox.warning(self, self.t("app"), self.t("For a central installation, stop the POS server and restore the backup on the server PC."))
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose backup to restore", str(BACKUP_DIR), "SQLite database (*.db)")
        if not path: return
        answer = QMessageBox.warning(self, self.t("Restore database"), self.t("This will replace the current product, sales, user and inventory data. Make a backup first. Continue?"), QMessageBox.Yes | QMessageBox.No)
        if answer != QMessageBox.Yes: return
        try:
            emergency = BACKUP_DIR / f"before_restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
            db.backup_database(emergency)
            db.restore_database(path)
        except Exception as exc:
            QMessageBox.critical(self, self.t("app"), f"Restore failed: {exc}"); return
        QMessageBox.information(self, self.t("app"), self.t("Backup restored. Close and restart the POS to reload the restored accounts and data."))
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
            QMessageBox.information(self, self.t("app"), self.t("Backup saved. Restoring it into a separate database passed verification."))
        except Exception as exc:
            QMessageBox.warning(self, self.t("app"), f"Backup failed: {exc}")
        finally:
            self.verify_backup_button.setEnabled(True)
            self.refresh_backup_status()

    def refresh_activity(self):
        if not self.is_admin() or not hasattr(self, "activity_table"): return
        rows = db.activity_log()
        self._fill_table(self.activity_table, rows, lambda r: [r["created_at"], r["username"], r["action"], r["details"]])
