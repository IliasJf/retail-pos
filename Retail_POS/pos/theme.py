"""Shared desktop theme for the register, management pages and dialogs."""

STYLESHEET = """
QMainWindow, QDialog, QWidget {
    background:#f4f7f6; color:#243b32; font-family:"Segoe UI"; font-size:14px;
}
QLabel { background:transparent; }
QFrame#topBar { background:#ffffff; border-bottom:1px solid #e0e8e3; }
QPushButton#homeButton { background:#e6f1ea; color:#174b34; border:1px solid #cfe3d6; border-radius:8px; padding:8px 14px; font-weight:600; }
QPushButton#homeButton:hover { background:#d8ebdf; }
QLabel#homeGroup { color:#5b7064; font-size:12px; font-weight:700; letter-spacing:1px; }
QPushButton#homeLink { background:#ffffff; border:1px solid #d3dfd7; border-radius:8px; padding:8px 14px; color:#193c2c; }
QPushButton#homeLink:hover { border-color:#1c6847; background:#f6fbf8; }
#navigation, #navigation QWidget { background:#ffffff; }
#brand { color:#174b36; font-size:20px; font-weight:700; padding:2px 8px; }
#userLabel { color:#52665b; font-size:13px; padding:0 4px; }
#sidebarDivider { background:#e0e8e3; }
QToolButton#navHeading, QPushButton#navHeading {
    color:#65756b; background:transparent; border:0; padding:4px 8px;
    font-size:11px; font-weight:600; text-align:left;
}
QPushButton#nav {
    color:#42574b; background:transparent; border:1px solid transparent;
    text-align:left; padding:8px 12px; border-radius:8px; font-size:14px;
}
QPushButton#nav:hover { background:#f0f5f1; color:#173c2d; }
QPushButton#nav:checked { background:#e4f2e8; color:#174b34; font-weight:600; border-color:#d5e8da; }
QPushButton#navHeading:hover { background:transparent; color:#173c2d; }
QPushButton#nav:focus, QToolButton#navHeading:focus, QPushButton#navHeading:focus { border:1px solid #679479; }
QPushButton#logout { background:transparent; border:1px solid #d3dfd7; border-radius:8px; color:#52665b; padding:8px 12px; }
QPushButton#logout:hover { background:#f0f5f1; }
#pageTitle { font-size:22px; font-weight:700; color:#193c2c; }
QFrame#statCard { background:#ffffff; border:1px solid #e0e8e3; border-radius:10px; }
QLabel#cardTitle { color:#5b7164; font-size:12px; }
QLabel#cardValue { color:#1d4631; font-size:28px; font-weight:700; }
QFrame#statCard[emphasis="true"] { background:#e7f2e9; border-color:#d4e6d9; }
QFrame#paymentPanel { background:#ffffff; border:1px solid #dce6df; border-radius:12px; }
QScrollArea#paymentScroll, QWidget#paymentFields { background:#ffffff; border:0; border-radius:12px; }
QLabel#panelHeading { font-size:18px; font-weight:600; color:#193c2c; }
QLabel#fieldLabel { font-size:12px; color:#5b7164; }
QLabel#checkoutTotal { font-size:38px; font-weight:700; color:#174b34; }
QLabel#changeAmount { color:#276b46; font-size:14px; font-weight:600; }
QLabel#checkoutError { color:#a33d36; font-size:12px; }
QPushButton#homeTile { background:#ffffff; border:1px solid #d3dfd7; border-radius:12px; min-height:140px; min-width:150px; text-align:left; }
QPushButton#homeTile[compact="true"] { min-height:96px; }
QPushButton#homeTile:hover { border-color:#1c6847; background:#f6fbf8; }
QPushButton#homeTile:pressed { background:#dfeee4; }
QLabel#homeTileNumber { color:#1c6847; background:#e6f1ea; border-radius:11px; min-width:22px; max-width:22px; min-height:22px; max-height:22px; qproperty-alignment:AlignCenter; font-weight:700; font-size:13px; }
QLabel#homeTileLabel { color:#193c2c; font-size:19px; font-weight:600; background:transparent; }
QLabel#homeTileDetail { color:#5b7064; font-size:13px; background:transparent; }
QPushButton#homeTilePrimary { background:#1c6847; border:1px solid #1c6847; border-radius:12px; min-height:140px; min-width:150px; }
QPushButton#homeTilePrimary:hover { background:#17573b; }
QPushButton#homeTilePrimary QLabel#homeTileLabel, QPushButton#homeTilePrimary QLabel#homeTileDetail { color:#ffffff; }
QPushButton#homeTilePrimary QLabel#homeTileNumber { color:#1c6847; background:#ffffff; }
QWidget#lockOverlay { background:rgba(16, 42, 30, 0.95); }
QFrame#lockCard { background:#ffffff; border-radius:14px; }
QLabel#lockTitle { font-size:22px; font-weight:700; color:#193c2c; }
QLabel#lockError { color:#a33d36; font-weight:600; }
QPushButton#methodButton { background:#ffffff; border:1px solid #d3dfd7; border-radius:8px; font-size:15px; font-weight:600; color:#193c2c; }
QPushButton#methodButton:checked { background:#1c6847; border-color:#1c6847; color:#ffffff; }
QWidget#customerDisplay { background:#112b1f; }
QWidget#customerDisplay QWidget { background:transparent; }
QWidget#customerDisplay QLabel { color:#ffffff; background:transparent; }
QLabel#cdStore { font-size:30px; font-weight:600; color:#a9c9b6; }
QLabel#cdMessage { font-size:64px; font-weight:700; }
QLabel#cdDetail { font-size:36px; color:#d9ecdf; }
QLabel#cdLastName { font-size:44px; font-weight:700; }
QLabel#cdLastDetail { font-size:30px; color:#d9ecdf; }
QWidget#customerDisplay QFrame#cdLines { background:rgba(255,255,255,0.07); border-radius:14px; padding:14px; }
QLabel#cdLine { font-size:24px; color:#d9ecdf; }
QLabel#cdCustomer { font-size:22px; color:#a9c9b6; }
QLabel#cdCaption { font-size:22px; color:#a9c9b6; }
QLabel#cdDue { font-size:72px; font-weight:800; }
QLabel#cdCash { font-size:28px; color:#d9ecdf; }
QLabel#cdChange { font-size:44px; font-weight:700; color:#8fe3b0; }
QLabel#tillStatus { color:#4d6656; font-size:12px; }
QWidget[touch="true"] QPushButton { min-height:40px; font-size:14px; padding:4px 8px; }
QFrame#touchPanel QPushButton { padding:2px 4px; font-size:13px; }
QFrame#touchPanel QPushButton#keypad { font-size:22px; }
QFrame#touchPanel QPushButton#keypadEnter { font-size:16px; }
QPushButton#touchAction { background:#ffffff; border:1px solid #d3dfd7; }
QPushButton#touchTarget { background:#1c6847; border-color:#1c6847; color:#ffffff; font-weight:600; }
QFrame#touchPanel { background:#eef3f0; border-radius:10px; }
QPushButton#keypad { background:#ffffff; border:1px solid #d3dfd7; border-radius:8px; min-height:40px; min-width:54px;
    font-size:20px; font-weight:600; color:#193c2c; }
QPushButton#keypad:pressed { background:#dfeee4; }
QPushButton#keypadEnter { background:#1c6847; border-color:#1c6847; color:#ffffff; border-radius:8px; min-height:42px;
    font-size:17px; font-weight:600; }
QFrame#saleProblem { background:#fff6e8; border:1px solid #f0d9b0; border-radius:8px; }
QLabel#saleProblemText { color:#6b4410; font-size:13px; font-weight:600; }
QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox, QDateEdit {
    background:#ffffff; border:1px solid #dbe5df; border-radius:7px; padding:8px;
    min-height:20px; selection-background-color:#d6eadc; selection-color:#193c2c;
    placeholder-text-color:#63796b;
}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus, QDateEdit:focus {
    border:1px solid #4f8863; background:#ffffff;
}
QLineEdit:disabled, QComboBox:disabled, QDoubleSpinBox:disabled {
    background:#f0f3f1; color:#6b7a70; border-color:#e5ebe7;
}
QComboBox::drop-down { border:0; width:26px; }
QComboBox QAbstractItemView { background:#ffffff; border:1px solid #dbe5df; selection-background-color:#e4f2e8; selection-color:#193c2c; padding:4px; }
QPushButton {
    background:#ffffff; color:#354f40; border:1px solid #dbe5df;
    border-radius:7px; padding:8px 12px; min-height:18px;
}
QPushButton:hover { background:#eef5f0; border-color:#bbd3c2; }
QPushButton:pressed { background:#dcebe1; }
QPushButton:focus { border-color:#4f8863; }
QPushButton:disabled { background:#f0f3f1; color:#738178; border-color:#e5ebe7; }
QPushButton#primary { background:#1c6847; border-color:#1c6847; color:#ffffff; font-weight:600; }
QPushButton#primary:hover { background:#155638; border-color:#155638; }
QPushButton#primary:pressed { background:#10442d; }
QPushButton#primary:disabled { background:#d8e4dc; border-color:#d8e4dc; color:#546f5d; }
QPushButton#secondary { background:#edf4ef; border-color:#edf4ef; color:#315740; }
QPushButton#secondary:hover { background:#e0ece3; border-color:#d4e4d9; }
QPushButton#danger { background:#fff3f1; color:#a63e37; border-color:#eed8d4; }
QPushButton#danger:hover { background:#fbe5e1; }
QTableWidget {
    background:#ffffff; alternate-background-color:#fafcfb; color:#2b4435;
    border:1px solid #e0e8e3; border-radius:10px; selection-background-color:#e6f1e9;
    selection-color:#193c2c; outline:0;
}
QTableWidget::item { padding:6px 8px; border-bottom:1px solid #f0f4f1; }
QTableWidget::item:selected { background:#e6f1e9; color:#193c2c; }
QTableWidget#panelTable { border:0; border-radius:0; }
QHeaderView { background:#ffffff; }
QHeaderView::section {
    background:#f6f9f7; color:#5b7164; border:0; border-bottom:1px solid #e0e8e3;
    padding:12px 8px; font-size:12px; font-weight:600;
}
QGroupBox {
    background:#ffffff; border:1px solid #e0e8e3; border-radius:10px;
    margin-top:20px; padding:14px 8px 8px; font-weight:600;
}
QGroupBox::title { subcontrol-origin:margin; subcontrol-position:top left; left:4px; padding:0 4px; color:#304d3b; }
QPlainTextEdit, QTextEdit { background:#ffffff; border:1px solid #dbe5df; border-radius:8px; padding:10px; selection-background-color:#d6eadc; }
QCheckBox { spacing:8px; padding:4px 0; }
QCheckBox::indicator { width:17px; height:17px; }
QScrollArea { border:0; background:transparent; }
QScrollBar:vertical { background:#f0f4f1; width:7px; margin:2px; }
QScrollBar::handle:vertical { background:#becfc3; min-height:28px; border-radius:3px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:transparent; }
QScrollBar:horizontal { background:#f0f4f1; height:7px; margin:2px; }
QScrollBar::handle:horizontal { background:#becfc3; min-width:28px; border-radius:3px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width:0; }
QToolTip { background:#173c2d; color:#ffffff; border:0; padding:6px 9px; }
"""
