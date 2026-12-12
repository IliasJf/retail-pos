from pathlib import Path
from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QFormLayout, QLineEdit, QDoubleSpinBox, QPushButton,
    QHBoxLayout, QVBoxLayout, QLabel, QFileDialog, QDialogButtonBox, QMessageBox, QComboBox,
    QPlainTextEdit, QDateEdit, QSpinBox, QCheckBox)
from PySide6.QtPrintSupport import QPrinter, QPrintDialog
from PySide6.QtGui import QTextDocument
from .camera import CameraDialog
from .images import absolute_image_path
from .auth import _t
from .receipts import currency_symbol

TAX_RATE_CHOICES = ("0", "7", "10", "14", "20")


class ProductDialog(QDialog):
    def __init__(self, language, product=None, parent=None):
        super().__init__(parent)
        self.t = language
        self.product = product
        self.photo_source = str(absolute_image_path(product["image_path"])) if product and absolute_image_path(product["image_path"]) else ""
        self.setWindowTitle(self.t("edit_product") if product else self.t("add_product"))
        self.setMinimumWidth(500)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(18)
        form = QFormLayout()
        form.setVerticalSpacing(12)
        self.barcode = QLineEdit()
        self.scale_code = QLineEdit()
        self.scale_code.setMaxLength(5)
        self.scale_code.setPlaceholderText(_t("5 digits, e.g. 00123; for products priced per kg"))
        self.scale_code.setToolTip(_t("Assign the same 5-digit PLU in your weighing scale. Leave blank for ordinary products."))
        self.name = QLineEdit()
        self.barcode.returnPressed.connect(self.name.setFocus)
        self.category = QLineEdit()
        self.base_unit = QLineEdit("piece")
        self.base_unit.setMaxLength(24)
        self.base_unit.setToolTip(_t("The unit used for stock and price, e.g. piece, kg, litre."))
        self.cost = QDoubleSpinBox(); self.cost.setRange(0, 999999999); self.cost.setDecimals(2); self.cost.setPrefix(currency_symbol() + " ")
        self.price = QDoubleSpinBox(); self.price.setRange(0, 999999999); self.price.setDecimals(2); self.price.setPrefix(currency_symbol() + " ")
        self.stock = QDoubleSpinBox(); self.stock.setRange(0, 999999999); self.stock.setDecimals(3)
        self.tax_rate = QComboBox(); self.tax_rate.setEditable(True)
        self.tax_rate.addItems(TAX_RATE_CHOICES)
        self.tax_rate.setToolTip(_t("Tax percentage included in the selling price (Morocco TVA: 20, 14, 10, 7 or 0)."))
        self.price.setToolTip(_t("For products with a Scale PLU, enter the selling price per kilogram."))
        self.stock.setToolTip(_t("For products with a Scale PLU, maintain stock in kilograms."))
        for label, widget in [("barcode", self.barcode), ("scale_plu", self.scale_code), ("name", self.name), ("category", self.category), ("base_unit", self.base_unit), ("cost_price", self.cost), ("selling_price", self.price), ("tax_rate", self.tax_rate), ("stock", self.stock)]:
            form.addRow(self.t(label), widget)
        root.addLayout(form)
        photo_row = QHBoxLayout()
        self.preview = QLabel(self.t("photo_missing"))
        self.preview.setFixedSize(120, 120)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background:#f1f6f2;border:1px dashed #b8ccc0;border-radius:8px")
        self.upload_button = QPushButton(self.t("choose_photo")); self.upload_button.clicked.connect(self.choose_photo)
        self.camera_button = QPushButton(self.t("take_photo")); self.camera_button.clicked.connect(self.take_photo)
        self.clear_button = QPushButton(self.t("clear_photo")); self.clear_button.clicked.connect(self.clear_photo)
        buttons = QVBoxLayout(); buttons.addWidget(self.upload_button); buttons.addWidget(self.camera_button); buttons.addWidget(self.clear_button); buttons.addStretch()
        photo_row.addWidget(self.preview); photo_row.addLayout(buttons); photo_row.addStretch()
        root.addWidget(QLabel(self.t("photo")))
        root.addLayout(photo_row)
        if product:
            self.barcode.setText(product["barcode"] or "")
            self.scale_code.setText(product["scale_code"] or "")
            self.name.setText(product["name"])
            self.category.setText(product["category"] or "")
            self.base_unit.setText(product.get("base_unit", "piece") if isinstance(product, dict) else (product["base_unit"] or "piece"))
            self.cost.setValue(product["cost_price"] or 0)
            self.price.setValue(product["price"])
            self.stock.setValue(product["stock"])
            self.tax_rate.setCurrentText(f"{float(product['tax_rate'] or 0):g}")
            self.update_preview()
        buttons_box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons_box.button(QDialogButtonBox.Save).setText(self.t("save"))
        buttons_box.button(QDialogButtonBox.Save).setObjectName("primary")
        buttons_box.button(QDialogButtonBox.Cancel).setText(self.t("cancel"))
        buttons_box.accepted.connect(self.accept); buttons_box.rejected.connect(self.reject)
        root.addWidget(buttons_box)

    def choose_photo(self):
        path, _ = QFileDialog.getOpenFileName(self, self.t("choose_photo"), "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            self.photo_source = path
            self.update_preview()

    def take_photo(self):
        dialog = CameraDialog(self)
        if dialog.exec() == QDialog.Accepted and dialog.saved_path:
            self.photo_source = dialog.saved_path
            self.update_preview()

    def clear_photo(self):
        self.photo_source = ""
        self.preview.setPixmap(QPixmap())
        self.preview.setText(self.t("photo_missing"))

    def update_preview(self):
        pix = QPixmap(self.photo_source)
        if not pix.isNull():
            self.preview.setText("")
            self.preview.setPixmap(pix.scaled(116, 116, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def values(self):
        return {"barcode": self.barcode.text().strip(), "scale_code": self.scale_code.text().strip(), "name": self.name.text().strip(), "category": self.category.text().strip(), "base_unit": self.base_unit.text().strip() or "piece",
                "cost_price": self.cost.value(), "price": self.price.value(), "stock": self.stock.value(), "photo_source": self.photo_source,
                "tax_rate": self.tax_rate.currentText().strip().rstrip("%") or "0"}


class UserDialog(QDialog):
    def __init__(self, translate, parent=None):
        super().__init__(parent)
        self.t = translate
        self.setWindowTitle(self.t("create_user"))
        form = QFormLayout(self)
        self.username = QLineEdit()
        self.password = QLineEdit(); self.password.setEchoMode(QLineEdit.Password)
        self.role = QComboBox(); self.role.addItem(self.t("cashier_role"), "cashier"); self.role.addItem(self.t("supervisor_role"), "supervisor"); self.role.addItem(self.t("admin"), "admin")
        form.addRow(self.t("username"), self.username)
        form.addRow(self.t("password"), self.password)
        form.addRow(self.t("role"), self.role)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); form.addRow(buttons)


class ReceiptDialog(QDialog):
    def __init__(self, receipt_text, translate, parent=None):
        super().__init__(parent)
        self.setWindowTitle(translate("sale_completed"))
        self.resize(520, 600)
        layout = QVBoxLayout(self)
        self.text = QPlainTextEdit(); self.text.setReadOnly(True); self.text.setPlainText(receipt_text)
        # The app stylesheet sets Segoe UI everywhere; receipts need a fixed-width font and no wrapping.
        self.text.setStyleSheet("font-family: Consolas, 'Courier New', monospace; font-size: 12px;")
        self.text.setLineWrapMode(QPlainTextEdit.NoWrap)
        layout.addWidget(self.text, 1)
        row = QHBoxLayout()
        self.print_button = QPushButton(translate("print_receipt")); self.print_button.setObjectName("primary")
        self.close_button = QPushButton(translate("close")); self.close_button.clicked.connect(self.accept)
        self.print_button.clicked.connect(self.print_receipt)
        row.addWidget(self.print_button); row.addWidget(self.close_button); layout.addLayout(row)

    def print_receipt(self):
        from . import printing
        try:
            if printing.print_text(self.text.toPlainText(), self):
                self.accept()
        except Exception as exc:
            QMessageBox.warning(self, _t("Print receipt"), str(exc))


class PromotionDialog(QDialog):
    def __init__(self, product, offer=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Promotion for {product['name']}")
        self.product_id = product["id"]
        offer = offer or {}
        form = QFormLayout(self)
        self.name = QLineEdit(offer.get("name", ""))
        self.starts_on = QDateEdit(QDate.fromString(offer.get("starts_on", ""), Qt.ISODate)
                                   if offer else QDate.currentDate())
        self.ends_on = QDateEdit(QDate.fromString(offer.get("ends_on", ""), Qt.ISODate)
                                 if offer else QDate.currentDate())
        for field in (self.starts_on, self.ends_on):
            field.setCalendarPopup(True)
            field.setDisplayFormat("yyyy-MM-dd")
        self.kind = QComboBox()
        self.kind.addItem(_t("Percentage discount"), "percent")
        self.kind.addItem(_t("Fixed-price bundle"), "bundle")
        self.kind.setCurrentIndex(self.kind.findData(offer.get("kind", "percent")))
        self.value = QDoubleSpinBox()
        self.value.setRange(0.01, 999999999)
        self.value.setValue(offer.get("value", 10))
        self.bundle_qty = QSpinBox()
        self.bundle_qty.setRange(2, 999999)
        self.bundle_qty.setValue(offer.get("bundle_qty", 2))
        self.coupon = QLineEdit(offer.get("coupon", ""))
        self.members_only = QCheckBox(_t("Require a registered customer"))
        self.members_only.setChecked(bool(offer.get("members_only")))
        form.addRow(_t("Offer name"), self.name)
        form.addRow(_t("Starts on"), self.starts_on)
        form.addRow(_t("Ends on"), self.ends_on)
        form.addRow(_t("Offer type"), self.kind)
        self.value_label = QLabel()
        form.addRow(self.value_label, self.value)
        form.addRow(_t("Units per bundle"), self.bundle_qty)
        form.addRow(_t("Coupon code (optional)"), self.coupon)
        form.addRow(self.members_only)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.kind.currentIndexChanged.connect(self.update_kind)
        self.update_kind()

    def update_kind(self):
        bundle = self.kind.currentData() == "bundle"
        self.bundle_qty.setEnabled(bundle)
        self.value_label.setText(f"Bundle price ({currency_symbol()})" if bundle else "Discount (%)")

    def offer(self):
        return {
            "product_id": self.product_id,
            "name": self.name.text(),
            "starts_on": self.starts_on.date().toString(Qt.ISODate),
            "ends_on": self.ends_on.date().toString(Qt.ISODate),
            "kind": self.kind.currentData(),
            "value": self.value.value(),
            "bundle_qty": self.bundle_qty.value(),
            "coupon": self.coupon.text(),
            "members_only": self.members_only.isChecked(),
        }


class SupervisorApprovalDialog(QDialog):
    def __init__(self, summary, button_text, parent=None, *, request_reason=False):
        super().__init__(parent)
        self.setWindowTitle(_t("Supervisor approval"))
        layout = QVBoxLayout(self)
        review = QLabel(summary)
        review.setTextFormat(Qt.PlainText)
        review.setWordWrap(True)
        layout.addWidget(review)
        form = QFormLayout()
        self.reason = QLineEdit()
        self.reason.setMaxLength(250)
        if request_reason:
            form.addRow(_t("Reason"), self.reason)
        else:
            self.reason.hide()
        self.username = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        form.addRow(_t("Administrator username"), self.username)
        form.addRow(_t("Administrator password"), self.password)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(button_text)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
