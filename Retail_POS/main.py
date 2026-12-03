import sys
from PySide6.QtWidgets import QApplication
from pos.database import initialize
from pos.auth import LoginDialog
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
    window = MainWindow(login.user)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
