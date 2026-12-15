"""The customer display window: full screen on a second monitor, or a normal window for trying it out."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from ..receipts import money


def _label(name, text="", wrap=False):
    label = QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


class CustomerDisplay(QWidget):
    """Shows the store name when idle, the items and amount due while scanning, the change while paying,
    and thanks after the sale. Never takes keyboard focus away from the till."""

    def __init__(self, translate):
        super().__init__(None, Qt.Window)
        self.t = translate
        self.mode = "idle"
        self.thanks_seconds = 6.0
        self.setObjectName("customerDisplay")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setWindowTitle("Retail POS")
        self.pages = QStackedWidget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(48, 40, 48, 40)
        outer.addWidget(self.pages)

        # Message page: idle welcome, thanks after a sale, paused while locked.
        message = QWidget()
        layout = QVBoxLayout(message)
        layout.addStretch(1)
        self.store_label = _label("cdStore")
        self.message_label = _label("cdMessage", wrap=True)
        self.detail_label = _label("cdDetail", wrap=True)
        for widget in (self.store_label, self.message_label, self.detail_label):
            widget.setAlignment(Qt.AlignCenter)
            layout.addWidget(widget)
        layout.addStretch(1)
        self.pages.addWidget(message)

        # Ticket page: last item large, recent lines, and the money on the right.
        ticket = QWidget()
        row = QHBoxLayout(ticket)
        row.setSpacing(36)
        left = QVBoxLayout()
        self.last_name = _label("cdLastName", wrap=True)
        self.last_detail = _label("cdLastDetail")
        self.lines_box = QFrame()
        self.lines_box.setObjectName("cdLines")
        self.lines_layout = QVBoxLayout(self.lines_box)
        self.lines_layout.setSpacing(6)
        left.addWidget(self.last_name)
        left.addWidget(self.last_detail)
        left.addSpacing(18)
        left.addWidget(self.lines_box, 1)
        right = QVBoxLayout()
        self.customer_label = _label("cdCustomer", wrap=True)
        self.due_caption = _label("cdCaption")
        self.due_label = _label("cdDue")
        self.cash_label = _label("cdCash")
        self.change_label = _label("cdChange")
        self.count_label = _label("cdCaption")
        for widget in (self.customer_label, self.due_caption, self.due_label, self.count_label, self.cash_label, self.change_label):
            right.addWidget(widget)
        right.addStretch(1)
        row.addLayout(left, 3)
        row.addLayout(right, 2)
        self.pages.addWidget(ticket)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.show_idle)
        self._store = ""

    # --- Placement ---------------------------------------------------------------
    def open_on(self, choice):
        """choice: "window" (a normal window, to try it) or "screen:N" (full screen on monitor N)."""
        if choice.startswith("screen:"):
            screens = QGuiApplication.screens()
            index = int(choice.split(":", 1)[1])
            if 0 <= index < len(screens):
                self.setWindowFlag(Qt.FramelessWindowHint, True)
                self.setGeometry(screens[index].geometry())
                self.showFullScreen()
                return True
            return False
        self.resize(1024, 600)
        self.show()
        return True

    # --- States -------------------------------------------------------------------
    def _message(self, mode, message, detail=""):
        self._timer.stop()
        self.mode = mode
        self.store_label.setText(self._store)
        self.message_label.setText(message)
        self.detail_label.setText(detail)
        self.pages.setCurrentIndex(0)

    def show_idle(self):
        self._message("idle", self.t("Welcome"))

    def show_paused(self):
        self._message("paused", self.t("This till is paused"), self.t("Please wait a moment."))

    def show_thanks(self, change=None):
        detail = f"{self.t('change')}: {money(change)}" if change else ""
        self._message("done", self.t("thank_you"), detail)
        self._timer.start(int(self.thanks_seconds * 1000))

    def set_state(self, state):
        self._store = state["store"]
        if self.mode in ("done", "paused") and state["mode"] == "idle":
            return  # keep the thanks (it times out) or the pause (ends on unlock)
        if state["mode"] == "idle":
            self.show_idle()
            return
        self._timer.stop()
        self.mode = state["mode"]
        last = state["last"]
        self.last_name.setText(last["name"])
        self.last_detail.setText(self._qty_text(last) + f"   {money(last['total'])}")
        while self.lines_layout.count():
            item = self.lines_layout.takeAt(0)
            if item.widget():
                item.widget().hide()  # gone at once, not when Qt gets round to deleting it
                item.widget().deleteLater()
        for line in state["lines"]:
            entry = QWidget()
            entry_row = QHBoxLayout(entry)
            entry_row.setContentsMargins(0, 0, 0, 0)
            entry_row.addWidget(_label("cdLine", f"{line['name']}  ·  {self._qty_text(line)}"), 1)
            entry_row.addWidget(_label("cdLine", money(line["total"])))
            self.lines_layout.addWidget(entry)
        self.lines_layout.addStretch(1)
        customer = state["customer"]
        if customer:
            text = self.t("Hello {name}").format(name=customer)
            if state["points"] is not None:
                text += " · " + self.t("{points} points").format(points=state["points"])
            if state["points_paid"]:
                text += "\n" + self.t("Paid with points: {amount}").format(amount=money(state["points_paid"]))
            self.customer_label.setText(text)
        else:
            self.customer_label.setText("")
        self.due_caption.setText(self.t("Amount due"))
        self.due_label.setText(money(state["due"]))
        self.count_label.setText(self.t("{n} lines on the ticket").format(n=state["count"]))
        paying = state["mode"] == "payment"
        self.cash_label.setVisible(paying and state["cash"] is not None)
        self.change_label.setVisible(paying and state["change"] is not None)
        if state["cash"] is not None:
            self.cash_label.setText(f"{self.t('Cash received')}: {money(state['cash'])}")
        if state["change"] is not None:
            self.change_label.setText(f"{self.t('change')}: {money(state['change'])}")
        self.pages.setCurrentIndex(1)

    def _qty_text(self, line):
        qty = line["qty"]
        if line["unit"] in ("kg", "l"):
            return f"{qty:.3f} {line['unit']} × {money(line['price'])}"
        shown = int(qty) if float(qty).is_integer() else qty
        return f"{shown} × {money(line['price'])}"
