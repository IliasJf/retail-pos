"""Home screen: the first thing a till shows after sign-in.

Large numbered tiles for the everyday jobs, filtered by role. Keys 1-9 open a tile, Enter opens Sell.
The sidebar stays available for everything else.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget


class HomePage(QWidget):
    """Page widget that turns number keys and Enter into tile presses."""

    def __init__(self, on_key):
        super().__init__()
        self._on_key = on_key
        self.setFocusPolicy(Qt.StrongFocus)

    def keyPressEvent(self, event):
        if not self._on_key(event.key()):
            super().keyPressEvent(event)


class HomeScreen:
    # (key, English label, managers only, one-line description)
    HOME_TILES = [
        ("checkout", "Sell", False, "Scan products and take payment"),
        ("price_check", "Price check", False, "Price, stock and offers for a product"),
        ("returns", "Refund", True, "Return items from a receipt"),
        ("receipt_lookup", "Receipt lookup", False, "Find and reprint a receipt"),
        ("delivery", "Delivery notes", True, "Receive goods from the depot or a supplier"),
        ("cash", "Cash management", False, "Shift, cash in and out, closing count"),
        ("open_drawer", "Open drawer", False, "Open the cash drawer with no sale"),
        ("lock", "Lock", False, "Lock the till while you step away"),
        ("more", "More", False, "Dashboard, reports, settings and other pages"),
        ("logout", "Log out", False, "End your session on this till"),
    ]

    def home_tiles(self):
        """Tiles this user may use, in order: (key, English label, handler)."""
        handlers = {
            "checkout": lambda: self.show_page("checkout"),
            "price_check": lambda: self.open_price_check(),
            "returns": lambda: self.show_page("returns"),
            "receipt_lookup": lambda: self.open_receipt_lookup(),
            "delivery": lambda: self.show_page("delivery"),
            "cash": lambda: self.show_page("cash"),
            "open_drawer": lambda: self.open_drawer_no_sale(),
            "lock": lambda: self.lock_till(),
            "more": lambda: self.show_page("more"),
            "logout": lambda: self.logout(),
        }
        return [(key, label, handlers[key]) for key, label, managers_only, _ in self.HOME_TILES
                if self.is_manager() or not managers_only]

    def _make_tile(self, number, key, label, detail, handler, primary=False):
        button = QPushButton()
        button.setObjectName("homeTilePrimary" if primary else "homeTile")
        button.setMaximumHeight(230)  # grow on big screens, up to a point
        button.setProperty("tileKey", key)
        button.setProperty("tileNumber", number)
        button.setFocusPolicy(Qt.NoFocus)
        button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        button.clicked.connect(lambda checked=False, run=handler: run())
        inner = QVBoxLayout(button)
        inner.setContentsMargins(16, 12, 16, 12)
        badge = QLabel(str(number % 10))
        badge.setObjectName("homeTileNumber")
        badge.setVisible(number <= 10)  # keys 1-9 and 0 reach the first ten tiles
        title = self._tt(QLabel(), label)
        title.setObjectName("homeTileLabel")
        description = self._tt(QLabel(), detail)
        description.setObjectName("homeTileDetail")
        for widget in (badge, title, description):
            widget.setAttribute(Qt.WA_TransparentForMouseEvents)
        title.setWordWrap(True)
        description.setWordWrap(True)
        inner.addWidget(badge, 0, Qt.AlignLeading | Qt.AlignTop)
        inner.addStretch()
        inner.addWidget(title)
        inner.addWidget(description)
        return button

    def _make_home(self):
        self._make_more()
        page = HomePage(self._home_key)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        self.home_status = QLabel()
        self.home_status.setObjectName("tillStatus")
        self.home_status.setTextFormat(Qt.RichText)
        layout.addWidget(self.home_status)
        grid = QGridLayout()
        grid.setSpacing(14)
        self.home_buttons = []
        descriptions = {key: text for key, _, _, text in self.HOME_TILES}
        for index, (key, label, handler) in enumerate(self.home_tiles()):
            button = self._make_tile(index + 1, key, label, descriptions[key], handler, primary=key == "checkout")
            grid.addWidget(button, index // 5, index % 5)
            self.home_buttons.append(button)
        layout.addLayout(grid, 3)
        hint = self._tt(QLabel(), "Press a tile's number (0 for the 10th), or Enter to sell. F10 comes back here from any page.")
        hint.setObjectName("muted")
        layout.addWidget(hint)
        layout.addStretch(1)
        self.page_map["home"] = page

    def _make_more(self):
        """More: the other pages this role may open, as tiles (Dashboard, Sales Reports, Settings, and the
        administrator's stock, business and system pages)."""
        page = HomePage(self._more_key)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        grid = QGridLayout()
        grid.setSpacing(14)
        tile_keys = {key for key, _, _, _ in self.HOME_TILES} | {"home"}
        self.more_buttons = {}
        index = 0
        for group_key, keys in self.nav_sections:
            for key in keys:
                if key in tile_keys:
                    continue
                button = self._make_tile(index + 1, key, key, group_key, lambda k=key: self.show_page(k))
                button.setProperty("compact", True)
                button.setMaximumHeight(130)
                grid.addWidget(button, index // 5, index % 5)
                self.more_buttons[key] = button
                index += 1
        layout.addLayout(grid)
        hint = self._tt(QLabel(), "Press a tile's number, or Esc to go back.")
        hint.setObjectName("muted")
        layout.addWidget(hint)
        layout.addStretch(1)
        self.page_map["more"] = page

    def _more_key(self, key):
        if key == Qt.Key_Escape:
            self.show_page("home")
            return True
        buttons = list(self.more_buttons.values())
        if Qt.Key_0 <= key <= Qt.Key_9:
            index = 9 if key == Qt.Key_0 else key - Qt.Key_1
            if index < len(buttons):
                buttons[index].click()
                return True
        return False

    def _home_key(self, key):
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self.show_page("checkout")
            return True
        if Qt.Key_0 <= key <= Qt.Key_9:
            index = 9 if key == Qt.Key_0 else key - Qt.Key_1
            if index < len(self.home_buttons):
                self.home_buttons[index].click()
                return True
        return False

    def refresh_home(self):
        self.refresh_till_status()
        self.page_map["home"].setFocus()

    def refresh_more(self):
        self.page_map["more"].setFocus()
