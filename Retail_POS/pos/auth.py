from PySide6.QtWidgets import QDialog, QFormLayout, QLineEdit, QPushButton, QLabel, QVBoxLayout
from .database import verify_login, default_admin_pending, change_own_password, get_setting
from .i18n import TRANSLATIONS


def _language():
    try:
        return get_setting("language", "en")
    except Exception:
        return "en"


def _t(text):
    """Translate sign-in texts using the saved language (English if it cannot be read yet)."""
    return TRANSLATIONS.get(_language(), {}).get(text, text)


LOCKED_MESSAGE = "Too many failed sign-in attempts for this account. Try again in a few minutes."


def _direction(dialog):
    if _language() == "ar":
        from PySide6.QtCore import Qt
        dialog.setLayoutDirection(Qt.RightToLeft)


class LoginDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        _direction(self)
        self.setWindowTitle(_t("Retail POS — Sign in"))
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
        self.username = QLineEdit()
        self.username.setPlaceholderText(_t("Username"))
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText(_t("Password"))
        form.addRow(_t("Username"), self.username)
        form.addRow(_t("Password"), self.password)
        layout.addLayout(form)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color:#5b7164")
        try:
            # Only show the published default login until it has been replaced.
            if default_admin_pending():
                self.error.setText(_t("First login: admin / admin123. You will be asked to choose a new password."))
        except Exception:
            pass
        layout.addWidget(self.error)
        button = QPushButton(_t("Sign in"))
        button.setObjectName("primary")
        button.clicked.connect(self.try_login)
        layout.addWidget(button)
        self.username.returnPressed.connect(self.password.setFocus)
        self.password.returnPressed.connect(self.try_login)

    def try_login(self):
        try:
            user = verify_login(self.username.text(), self.password.text())
        except Exception as exc:
            message = str(exc)
            self.error.setText(_t(LOCKED_MESSAGE) if message.startswith("Too many failed") else message)
            self.error.setStyleSheet("color:#dc2626")
            self.password.clear()
            return
        if user:
            self.user = user
            self.accept()
        else:
            self.error.setText(_t("Incorrect username or password."))
            self.error.setStyleSheet("color:#dc2626")
            self.password.clear()
            self.password.setFocus()


class ChangePasswordDialog(QDialog):
    """Change the signed-in user's own password. With forced=True it explains why it is required."""

    def __init__(self, username, *, forced=False, parent=None):
        super().__init__(parent)
        _direction(self)
        self.username = username
        self.setWindowTitle(_t("Choose a new password") if forced else _t("Change password"))
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(16)
        intro = QLabel(
            _t("This account is using a default or temporary password. Choose a new one to continue.")
            if forced else _t("Change the password for {username}.").format(username=username)
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        form.setVerticalSpacing(12)
        self.current = QLineEdit()
        self.new = QLineEdit()
        self.confirm = QLineEdit()
        for field in (self.current, self.new, self.confirm):
            field.setEchoMode(QLineEdit.Password)
        form.addRow(_t("Current password"), self.current)
        form.addRow(_t("New password (8+ characters)"), self.new)
        form.addRow(_t("Repeat new password"), self.confirm)
        layout.addLayout(form)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color:#dc2626")
        layout.addWidget(self.error)
        button = QPushButton(_t("Save new password"))
        button.setObjectName("primary")
        button.clicked.connect(self.save)
        layout.addWidget(button)
        self.confirm.returnPressed.connect(self.save)

    def save(self):
        if self.new.text() != self.confirm.text():
            self.error.setText(_t("The new passwords do not match."))
            return
        try:
            change_own_password(self.username, self.current.text(), self.new.text())
        except Exception as exc:
            self.error.setText(str(exc))
            return
        self.accept()
