"""Lock screen: covers the till while the cashier steps away. The ticket in progress is kept."""
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QFrame, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from .. import database as db
from .. import network


class LockOverlay(QWidget):
    """Full-window cover with a password box. Unlocks for the same user or any supervisor or administrator."""

    def __init__(self, window):
        super().__init__(window)
        self.window_ = window
        self.setObjectName("lockOverlay")
        self.setAttribute(Qt.WA_StyledBackground, True)
        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignCenter)
        card = QFrame()
        card.setObjectName("lockCard")
        card.setFixedWidth(380)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(28, 26, 28, 26)
        layout.setSpacing(10)
        self.title = QLabel()
        self.title.setObjectName("lockTitle")
        self.subtitle = QLabel()
        self.subtitle.setObjectName("muted")
        self.subtitle.setWordWrap(True)
        self.username = QLineEdit()
        self.username.setMaxLength(60)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.returnPressed.connect(self.try_unlock)
        self.error = QLabel()
        self.error.setObjectName("lockError")
        self.error.setWordWrap(True)
        self.unlock_button = QPushButton()
        self.unlock_button.setObjectName("primary")
        self.unlock_button.clicked.connect(self.try_unlock)
        # Only offered when the server cannot be reached, so a till is never stuck behind its lock screen.
        self.logout_button = QPushButton()
        self.logout_button.setObjectName("secondary")
        self.logout_button.clicked.connect(self.window_.logout)
        self.logout_button.hide()
        self.user_label = QLabel()
        self.user_label.setObjectName("fieldLabel")
        self.password_label = QLabel()
        self.password_label.setObjectName("fieldLabel")
        for widget in (self.title, self.subtitle, self.user_label, self.username, self.password_label, self.password,
                       self.error, self.unlock_button, self.logout_button):
            layout.addWidget(widget)
        outer.addWidget(card)
        self.hide()

    def show_locked(self):
        t = self.window_.t
        name = self.window_.current_user["username"]
        self.title.setText(t("Till locked"))
        self.subtitle.setText(t("Locked by {name} at {time}. Enter your password, or a supervisor's, to unlock.")
                              .format(name=name, time=datetime.now().strftime("%H:%M")))
        self.user_label.setText(t("Username"))
        self.password_label.setText(t("Password"))
        self.unlock_button.setText(t("Unlock"))
        self.logout_button.setText(t("logout"))
        self.logout_button.hide()
        self.username.setText(name)
        self.password.clear()
        self.error.clear()
        self.setGeometry(self.window_.rect())
        self.show()
        self.raise_()
        self.password.setFocus()

    def try_unlock(self):
        try:
            db.unlock_till(self.window_.current_user["username"], self.username.text(), self.password.text())
        except network.ServerUnreachable:
            self.password.clear()
            self.error.setText(self.window_.t("The server can't be reached, so the password can't be checked. "
                                              "Try again, or log out (the ticket in progress will be lost)."))
            self.logout_button.show()
            return
        except Exception as exc:
            self.password.clear()
            self.error.setText(self.window_.t(str(exc)))
            self.password.setFocus()
            return
        self.window_.finish_unlock()


class LockScreen:
    def _make_lock(self):
        self.lock_overlay = LockOverlay(self)
        self.lock_shortcut = QShortcut(QKeySequence("Ctrl+L"), self)
        self.lock_shortcut.setContext(Qt.WindowShortcut)
        self.lock_shortcut.activated.connect(self.lock_till)

    def is_locked(self):
        return hasattr(self, "lock_overlay") and self.lock_overlay.isVisible()

    def lock_till(self):
        if self.is_locked():
            return
        try:
            db.log_till_lock(self.current_user["username"])
        except Exception:
            pass  # locking must work even if the server is unreachable
        # A disabled central widget receives no clicks, keys or shortcuts; the overlay is not inside it.
        self.centralWidget().setEnabled(False)
        self.lock_overlay.show_locked()
        if getattr(self, "customer_display", None) is not None:
            self.customer_display.show_paused()

    def finish_unlock(self):
        self.lock_overlay.hide()
        self.centralWidget().setEnabled(True)
        if getattr(self, "customer_display", None) is not None:
            self.customer_display.show_idle()
            self.update_customer_display()
        if self.pages.currentIndex() == self.page_indices.get("checkout"):
            self.scan_input.setFocus()

    def keep_lock_overlay_sized(self):
        if self.is_locked():
            self.lock_overlay.setGeometry(self.rect())
