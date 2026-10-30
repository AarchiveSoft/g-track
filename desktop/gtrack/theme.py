"""Colors and Qt stylesheet, matching the dark petrol look of the other company tools."""

from __future__ import annotations

from resource_utils import rewrite_qss_resource_urls


PRIMARY = "#006b8d"
TEXT = "#eef6f9"
MUTED = "#8fa6b0"
SUCCESS = "#79d29d"
WARNING = "#f0b35e"
DANGER = "#ff8a80"


QSS = """
QMainWindow {
    background: #071017;
}

QWidget#CentralWidget {
    background: transparent;
}

QFrame#AppHeader {
    background: qlineargradient(
        x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(9, 32, 42, 0.98),
        stop:0.58 rgba(8, 43, 56, 0.98),
        stop:1 rgba(10, 31, 42, 0.98)
    );
    border: 1px solid rgba(120, 197, 222, 0.16);
    border-radius: 8px;
}

QFrame#Card {
    background: rgba(10, 26, 36, 0.98);
    border: 1px solid rgba(120, 197, 222, 0.11);
    border-radius: 8px;
}

QLabel {
    color: #eef6f9;
    background: transparent;
}

QLabel[role="appTitle"] {
    color: #f3fbfe;
    font-size: 22px;
    font-weight: 850;
}

QLabel[role="appCaption"],
QLabel[role="muted"] {
    color: #8fa6b0;
    font-size: 12px;
}

QLabel[role="panelTitle"] {
    color: #f3fbfe;
    font-size: 14px;
    font-weight: 800;
}

QLabel[role="counter"] {
    color: #d8edf4;
    font-size: 11px;
    font-weight: 700;
    padding: 2px 7px;
    border: 1px solid rgba(120, 197, 222, 0.14);
    border-radius: 6px;
    background: rgba(255, 255, 255, 0.045);
}

QLabel[role="value"] {
    color: #eef6f9;
    font-family: "Consolas", monospace;
    font-size: 13px;
}

QLabel[status="ok"] {
    color: #79d29d;
    font-weight: 700;
}

QLabel[status="warning"] {
    color: #f0b35e;
    font-weight: 700;
}

QLabel[status="error"] {
    color: #ff8a80;
    font-weight: 700;
}

QLineEdit,
QSpinBox,
QTableWidget,
QListWidget,
QComboBox {
    background: rgba(255, 255, 255, 0.045);
    color: #eef6f9;
    border: 1px solid rgba(120, 197, 222, 0.12);
    border-radius: 6px;
    padding: 3px 7px;
    selection-background-color: rgba(0, 108, 140, 0.35);
    selection-color: #ffffff;
}

QLineEdit,
QSpinBox,
QComboBox {
    min-height: 28px;
}

QLineEdit:hover,
QSpinBox:hover,
QComboBox:hover {
    border: 1px solid rgba(120, 197, 222, 0.24);
}

QLineEdit:focus,
QSpinBox:focus,
QComboBox:focus {
    border: 1px solid rgba(8, 122, 155, 0.90);
    background: rgba(255, 255, 255, 0.065);
}

QComboBox QAbstractItemView {
    background: #0c1f2a;
    color: #eef6f9;
    border: 1px solid rgba(120, 197, 222, 0.24);
    selection-background-color: rgba(0, 108, 140, 0.55);
}

QPushButton {
    background: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 #087a9b,
        stop:1 #05617d
    );
    color: white;
    border: 1px solid rgba(120, 197, 222, 0.18);
    border-radius: 7px;
    padding: 2px 12px;
    font-weight: 650;
    min-height: 30px;
}

QPushButton:hover {
    background: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 #007da3,
        stop:1 #006b8d
    );
}

QPushButton:disabled {
    background: rgba(255, 255, 255, 0.08);
    color: rgba(238, 246, 249, 0.45);
    border: 1px solid rgba(255, 255, 255, 0.06);
}

QPushButton#SecondaryButton {
    background: rgba(255, 255, 255, 0.045);
    color: #eef6f9;
    border: 1px solid rgba(120, 197, 222, 0.14);
}

QPushButton#SecondaryButton:hover {
    background: #006b8d;
}

QPushButton#DangerButton {
    background: rgba(255, 138, 128, 0.13);
    border: 1px solid rgba(255, 138, 128, 0.24);
    color: #ffd5d1;
}

QPushButton#DangerButton:hover {
    background: rgba(255, 138, 128, 0.25);
}

QListWidget {
    outline: none;
    padding: 4px;
}

/* No "color" here: it would override per-item colours (red watchdog warnings).
   Items inherit the list's text colour instead. */
QListWidget::item {
    padding: 4px 6px;
}

QTableWidget {
    outline: none;
    gridline-color: transparent;
    alternate-background-color: rgba(255, 255, 255, 0.02);
}

QTableWidget::item {
    padding: 4px 6px;
    border: none;
    color: #e8f2f6;
}

QTableWidget::item:selected {
    background: rgba(8, 122, 155, 0.30);
    color: #f3fbfe;
}

QHeaderView::section {
    background: rgba(255, 255, 255, 0.07);
    color: #dce8ed;
    border: none;
    border-bottom: 1px solid rgba(255, 255, 255, 0.10);
    padding: 7px 7px;
    font-weight: 800;
}

QTableCornerButton::section {
    background: transparent;
    border: none;
}

QCheckBox {
    spacing: 7px;
    color: #d8edf4;
}

QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid rgba(120, 197, 222, 0.30);
    background: rgba(255, 255, 255, 0.04);
}

QCheckBox::indicator:hover {
    border: 1px solid rgba(120, 197, 222, 0.55);
}

QCheckBox::indicator:checked {
    background: #087a9b;
    border: 1px solid #64c5dd;
    image: url(assets/icons/check.svg);
}

QScrollBar:vertical {
    background: transparent;
    width: 12px;
    margin: 4px;
}

QScrollBar::handle:vertical {
    background: rgba(255, 255, 255, 0.14);
    border-radius: 6px;
    min-height: 28px;
}

QScrollBar::handle:vertical:hover {
    background: rgba(255, 255, 255, 0.22);
}

QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical,
QScrollBar::sub-page:vertical {
    background: none;
    border: none;
}

QMenu {
    background: #0c1f2a;
    color: #eef6f9;
    border: 1px solid rgba(120, 197, 222, 0.24);
    padding: 5px;
}

QMenu::item {
    padding: 6px 24px 6px 12px;
    border-radius: 5px;
}

QMenu::item:selected {
    background: rgba(0, 108, 140, 0.55);
}

QMenu::separator {
    height: 1px;
    background: rgba(120, 197, 222, 0.12);
    margin: 5px 6px;
}

QMessageBox {
    background: #0c1f2a;
}

QDialog {
    background: #071017;
}

QTableWidget::indicator {
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid rgba(120, 197, 222, 0.30);
    background: rgba(255, 255, 255, 0.04);
}

QTableWidget::indicator:checked {
    background: #087a9b;
    border: 1px solid #64c5dd;
    image: url(assets/icons/check.svg);
}

QToolTip {
    background: #0c1f2a;
    color: #eef6f9;
    border: 1px solid rgba(120, 197, 222, 0.24);
}
"""


def app_stylesheet() -> str:
    """Return the application stylesheet with absolute asset URLs."""
    return rewrite_qss_resource_urls(QSS)
