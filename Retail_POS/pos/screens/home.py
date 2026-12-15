"""Home screen: the first thing a till shows after sign-in.

Large numbered tiles for the everyday jobs, filtered by role. Keys 1-9 open a tile, Enter opens Sell.
The sidebar stays available for everything else.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget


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
            "logout": lambda: self.logout(),
        }
        return [(key, label, handlers[key]) for key, label, managers_only, _ in self.HOME_TILES
                if self.is_manager() or not managers_only]

    def _make_home(self):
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
            number = index + 1
            button = QPushButton()
            button.setObjectName("homeTilePrimary" if key == "checkout" else "homeTile")
            button.setMaximumHeight(170)
            button.setProperty("tileKey", key)
            button.setProperty("tileNumber", number)
            button.setFocusPolicy(Qt.NoFocus)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            button.clicked.connect(lambda checked=False, run=handler: run())
            inner = QVBoxLayout(button)
            inner.setContentsMargins(16, 12, 16, 12)
            badge = QLabel(str(number))
            badge.setObjectName("homeTileNumber")
            badge.setAttribute(Qt.WA_TransparentForMouseEvents)
            title = self._tt(QLabel(), label)
            title.setObjectName("homeTileLabel")
            title.setAttribute(Qt.WA_TransparentForMouseEvents)
            title.setWordWrap(True)
            inner.addWidget(badge, 0, Qt.AlignLeading | Qt.AlignTop)
            inner.addStretch()
            inner.addWidget(title)
            detail = self._tt(QLabel(), descriptions[key])
            detail.setObjectName("homeTileDetail")
            detail.setAttribute(Qt.WA_TransparentForMouseEvents)
            detail.setWordWrap(True)
            inner.addWidget(detail)
            grid.addWidget(button, index // 3, index % 3)
            self.home_buttons.append(button)
        layout.addLayout(grid)
        hint = self._tt(QLabel(), "Press a tile's number, or Enter to sell. F10 comes back here from any page.")
        hint.setObjectName("muted")
        layout.addWidget(hint)
        layout.addSpacing(6)
        self._make_home_links(layout)
        layout.addStretch(1)
        self.page_map["home"] = page

    def _make_home_links(self, layout):
        """The other pages this role may open, one row per group (replaces the old left-hand menu)."""
        tile_keys = {key for key, _, _, _ in self.HOME_TILES} | {"home"}
        for group_key, keys in self.nav_sections:
            keys = [key for key in keys if key not in tile_keys]
            if not keys:
                continue
            row = QHBoxLayout()
            row.setSpacing(8)
            heading = QLabel()
            heading.setObjectName("homeGroup")
            heading.setFixedWidth(150)
            row.addWidget(heading)
            for key in keys:
                button = QPushButton()
                button.setObjectName("homeLink")
                button.setCheckable(True)
                button.setFocusPolicy(Qt.NoFocus)
                button.clicked.connect(lambda checked=False, k=key: self.show_page(k))
                row.addWidget(button)
                self.nav_buttons[key] = button
            row.addStretch(1)
            layout.addLayout(row)
            self.nav_groups[group_key] = (heading, None, keys)

    def _home_key(self, key):
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self.show_page("checkout")
            return True
        if Qt.Key_1 <= key <= Qt.Key_9:
            index = key - Qt.Key_1
            if index < len(self.home_buttons):
                self.home_buttons[index].click()
                return True
        return False

    def refresh_home(self):
        self.refresh_till_status()
        self.page_map["home"].setFocus()
