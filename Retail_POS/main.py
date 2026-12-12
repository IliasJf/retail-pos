import os
import sys
import tempfile


def self_test():
    """`RetailPOS.exe --self-test [report.txt]`: check this copy works, on a throwaway database."""
    args = sys.argv[sys.argv.index("--self-test") + 1:]
    report = os.path.abspath(args[0]) if args else os.path.join(tempfile.gettempdir(), "retailpos_selftest.txt")
    # Must be set before any pos module is imported: the data folder is chosen at import time.
    os.environ["RETAIL_POS_DATA_DIR"] = tempfile.mkdtemp(prefix="retailpos_selftest_")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from pos.selftest import run
    return run(report)


def main():
    if "--self-test" in sys.argv:
        return self_test()
    from PySide6.QtWidgets import QApplication
    from pos.database import initialize
    from pos.auth import LoginDialog, ChangePasswordDialog
    from pos.main_window import MainWindow
    from pos.theme import STYLESHEET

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
