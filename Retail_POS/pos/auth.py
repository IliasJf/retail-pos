from PySide6.QtWidgets import QDialog, QFormLayout, QLineEdit, QPushButton, QLabel, QVBoxLayout
from .database import verify_login


class LoginDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Retail POS — Sign in")
        self.setMinimumWidth(420)
        self.user = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(18)
        title = QLabel("RETAIL POS")
        title.setStyleSheet("font-size:24px;font-weight:700;color:#174b34")
        layout.addWidget(title)
        form = QFormLayout()
        form.setVerticalSpacing(12)
        self.username = QLineEdit("admin")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("Password")
        form.addRow("Username", self.username)
        form.addRow("Password", self.password)
        layout.addLayout(form)
        self.error = QLabel("First login: admin / admin123 — change it immediately.")
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color:#5b7164")
        layout.addWidget(self.error)
        button = QPushButton("Sign in")
        button.setObjectName("primary")
        button.clicked.connect(self.try_login)
        layout.addWidget(button)
        self.password.returnPressed.connect(self.try_login)

    def try_login(self):
        try:
            user = verify_login(self.username.text(), self.password.text())
        except Exception as exc:
            self.error.setText(str(exc))
            self.error.setStyleSheet("color:#dc2626")
            return
        if user:
            self.user = user
            self.accept()
        else:
            self.error.setText("Incorrect username or password.")
            self.error.setStyleSheet("color:#dc2626")
            self.password.clear()
            self.password.setFocus()
