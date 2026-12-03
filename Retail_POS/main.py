import sys
from PySide6.QtWidgets import QApplication
from pos.database import initialize
from pos.auth import LoginDialog, ChangePasswordDialog
from pos.main_window import MainWindow
from pos.theme import STYLESHEET


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Retail POS")
    app.setStyleSheet(STYLESHEET)
    initialize()
    login = LoginDialog()
    if login.exec() != LoginDialog.Accepted:
        return 0
    if login.user.get("must_change_password"):
        if ChangePasswordDialog(login.user["username"], forced=True).exec() != ChangePasswordDialog.Accepted:
            return 0
        login.user["must_change_password"] = False
    window = MainWindow(login.user)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
