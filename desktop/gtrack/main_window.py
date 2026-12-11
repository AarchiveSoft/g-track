"""Main window: received numbers, pairing details and settings."""

from __future__ import annotations

from datetime import datetime

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QCloseEvent, QColor, QGuiApplication, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from resource_utils import resource_path

from .qr_widget import QrCodeWidget
from .theme import DANGER
from .store import Scan

COLUMNS = ["Empfangen", "Sendungsnummer", "Paketdienst", "Gerät"]
CARRIER_NAMES = {"SWISS_POST": "Post", "UNKNOWN": "Unbekannt", "AMAZON": "Amazon", "POSTAL_S10": "Post (S10)",
                 "SSCC": "GS1 SSCC"}


def _label(text: str = "", role: str | None = None) -> QLabel:
    label = QLabel(text)
    if role:
        label.setProperty("role", role)
    return label


def _card(title: str) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
    """Card frame with a title row; returns (frame, body layout, title row for extras)."""
    frame = QFrame()
    frame.setObjectName("Card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 16)
    layout.setSpacing(10)
    title_row = QHBoxLayout()
    title_row.addWidget(_label(title, "panelTitle"))
    title_row.addStretch()
    layout.addLayout(title_row)
    return frame, layout, title_row


def _secondary(text: str) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("SecondaryButton")
    return button


def _set_status(label: QLabel, text: str, status: str) -> None:
    label.setText(text)
    label.setProperty("status", status)
    # Dynamic properties only restyle after a polish cycle.
    label.style().unpolish(label)
    label.style().polish(label)


class MainWindow(QMainWindow):
    """Pure view: emits user intents, the app controller applies them."""

    copy_requested = pyqtSignal(str)
    open_csv_requested = pyqtSignal()
    open_folder_requested = pyqtSignal()
    open_config_folder_requested = pyqtSignal()
    restart_requested = pyqtSignal()
    port_change_requested = pyqtSignal(int)
    csv_path_change_requested = pyqtSignal(str)
    new_token_requested = pyqtSignal()
    address_selected = pyqtSignal(str)
    clipboard_toggled = pyqtSignal(bool)
    notifications_toggled = pyqtSignal(bool)
    hidden_to_tray = pyqtSignal()
    manage_users_requested = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("G-Track Empfänger")
        self.resize(1080, 700)
        self.setMinimumSize(900, 600)
        icon_path = resource_path("assets/icons/icon.ico")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self._token = ""
        self._quitting = False

        central = QWidget()
        central.setObjectName("CentralWidget")
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)
        root.addWidget(self._build_header())

        body = QHBoxLayout()
        body.setSpacing(12)
        main = QVBoxLayout()
        main.setSpacing(12)
        main.addWidget(self._build_scans_card(), 3)
        main.addWidget(self._build_activity_card(), 1)
        body.addLayout(main, 3)
        side = QVBoxLayout()
        side.setSpacing(12)
        side.addWidget(self._build_pairing_card())
        side.addWidget(self._build_settings_card())
        side.addStretch()
        body.addLayout(side, 2)
        root.addLayout(body, 1)
        self.setCentralWidget(central)

    # --- building ---------------------------------------------------------------------------

    def _build_header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("AppHeader")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(14)

        logo = QLabel()
        pixmap = QPixmap(str(resource_path("assets/icon.png")))
        if not pixmap.isNull():
            logo.setPixmap(pixmap.scaled(44, 44, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
        layout.addWidget(logo)

        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(_label("G-Track Empfänger", "appTitle"))
        self.status_label = _label("Startet …", "appCaption")
        titles.addWidget(self.status_label)
        self.db_label = _label("", "appCaption")
        titles.addWidget(self.db_label)
        layout.addLayout(titles)
        layout.addStretch()

        self.last_contact_label = _label("", "muted")
        layout.addWidget(self.last_contact_label)
        return header

    def _build_scans_card(self) -> QFrame:
        frame, layout, title_row = _card("Empfangene Sendungsnummern")
        self.count_label = _label("0", "counter")
        title_row.insertWidget(1, self.count_label)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.cellDoubleClicked.connect(lambda row, _col: self._copy_row(row))
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        copy_button = QPushButton("Nummer kopieren")
        copy_button.setToolTip("Ausgewählte Nummer in die Zwischenablage (oder Doppelklick auf die Zeile)")
        copy_button.clicked.connect(lambda: self._copy_row(self.table.currentRow()))
        buttons.addWidget(copy_button)
        buttons.addStretch()
        open_csv = _secondary("CSV öffnen")
        open_csv.clicked.connect(self.open_csv_requested)
        buttons.addWidget(open_csv)
        open_folder = _secondary("Ordner öffnen")
        open_folder.clicked.connect(self.open_folder_requested)
        buttons.addWidget(open_folder)
        layout.addLayout(buttons)
        return frame

    def _build_activity_card(self) -> QFrame:
        frame, layout, _ = _card("Zuordnungen zu Aufträgen")
        self.activity_list = QListWidget()
        self.activity_list.setMinimumHeight(90)
        # Watchdog warnings are long; wrap them instead of a sideways scroll bar.
        self.activity_list.setWordWrap(True)
        layout.addWidget(self.activity_list)
        return frame

    def _build_pairing_card(self) -> QFrame:
        frame, layout, _ = _card("Handy verbinden")

        row = QHBoxLayout()
        row.setSpacing(16)
        self.qr = QrCodeWidget()
        self.qr.setFixedSize(190, 190)
        row.addWidget(self.qr, 0, Qt.AlignmentFlag.AlignTop)

        details = QGridLayout()
        details.setHorizontalSpacing(10)
        details.setVerticalSpacing(8)
        details.addWidget(_label("PC-Adresse", "muted"), 0, 0)
        self.address_combo = QComboBox()
        self.address_combo.currentTextChanged.connect(self._on_address_changed)
        details.addWidget(self.address_combo, 0, 1)
        details.addWidget(_label("Port", "muted"), 1, 0)
        self.port_value = _label("", "value")
        details.addWidget(self.port_value, 1, 1)
        details.addWidget(_label("Token", "muted"), 2, 0)
        self.token_value = _label("", "value")
        self.token_value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details.addWidget(self.token_value, 2, 1)
        copy_token = _secondary("Token kopieren")
        copy_token.clicked.connect(lambda: self.copy_requested.emit(self._token))
        details.addWidget(copy_token, 3, 1, Qt.AlignmentFlag.AlignLeft)
        new_token = QPushButton("Neues Token erzeugen")
        new_token.setObjectName("DangerButton")
        new_token.clicked.connect(self._confirm_new_token)
        details.addWidget(new_token, 4, 1, Qt.AlignmentFlag.AlignLeft)
        details.setRowStretch(5, 1)
        row.addLayout(details, 1)
        layout.addLayout(row)

        self.pairing_hint = _label("", "muted")
        self.pairing_hint.setWordWrap(True)
        self.pairing_hint.setOpenExternalLinks(True)
        layout.addWidget(self.pairing_hint)
        return frame

    def _build_settings_card(self) -> QFrame:
        frame, layout, _ = _card("Einstellungen")

        self.clipboard_check = QCheckBox("Neue Nummer in die Zwischenablage kopieren")
        self.clipboard_check.toggled.connect(self.clipboard_toggled)
        layout.addWidget(self.clipboard_check)
        self.notify_check = QCheckBox("Benachrichtigung bei neuer Nummer")
        self.notify_check.toggled.connect(self.notifications_toggled)
        layout.addWidget(self.notify_check)
        self.startup_label = _label("", "muted")
        self.startup_label.setWordWrap(True)
        layout.addWidget(self.startup_label)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.addWidget(_label("Port", "muted"), 0, 0)
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1024, 65535)
        grid.addWidget(self.port_spin, 0, 1)
        apply_port = _secondary("Übernehmen")
        apply_port.clicked.connect(lambda: self.port_change_requested.emit(self.port_spin.value()))
        grid.addWidget(apply_port, 0, 2)

        grid.addWidget(_label("CSV-Datei", "muted"), 1, 0)
        self.csv_label = _label("", "muted")
        self.csv_label.setWordWrap(True)
        self.csv_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(self.csv_label, 1, 1)
        change_csv = _secondary("Ändern …")
        change_csv.clicked.connect(self._choose_csv)
        grid.addWidget(change_csv, 1, 2)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        actions = QHBoxLayout()
        manage_users = _secondary("Benutzer verwalten …")
        manage_users.clicked.connect(self.manage_users_requested)
        actions.addWidget(manage_users)
        config_folder = _secondary("Konfigurationsordner")
        config_folder.setToolTip("Öffnet den Ordner mit config.json, Log und Galaxus-Dateien.\n"
                                 "Änderungen an config.json gelten nach «Neu starten».")
        config_folder.clicked.connect(self.open_config_folder_requested)
        actions.addWidget(config_folder)
        restart = _secondary("Neu starten")
        restart.setToolTip("Liest config.json neu ein und startet Empfang, E-Mails und Galaxus neu.\n"
                           "Dauert einige Sekunden; währenddessen werden keine Nummern empfangen.")
        restart.clicked.connect(self.restart_requested)
        actions.addWidget(restart)
        actions.addStretch()
        layout.addLayout(actions)
        return frame

    # --- updates from the controller ---------------------------------------------------------

    def set_listening(self, port: int) -> None:
        _set_status(self.status_label, f"● Empfangsbereit auf Port {port}", "ok")

    def set_listen_error(self, port: int, reason: str) -> None:
        _set_status(self.status_label, f"● Port {port} nicht verfügbar – {reason}", "error")

    def set_last_contact(self, text: str) -> None:
        self.last_contact_label.setText(text)

    def set_db_mode(self, text: str, status: str) -> None:
        _set_status(self.db_label, f"● {text}", status)

    def add_activity(self, text: str, warning: bool = False) -> None:
        item = QListWidgetItem(f"{datetime.now():%H:%M:%S}  {'⚠ ' if warning else ''}{text}")
        if warning:
            item.setForeground(QColor(DANGER))
        self.activity_list.insertItem(0, item)

    def set_pairing(self, addresses: list[str], selected: str, port: int, token: str, uri: str,
                    web_url: str = "") -> None:
        self._token = token
        hint = ("In G-Track im Tab <i>Scannen</i> diesen Code scannen. Er gilt für diesen PC, "
                "nicht für eine Person.")
        if web_url:
            hint += (f" Persönliche Codes für alle Nutzer: <a href='{web_url}' style='color:#78c5de'>"
                     f"{web_url}</a>")
        self.pairing_hint.setText(hint)
        self.address_combo.blockSignals(True)
        self.address_combo.clear()
        self.address_combo.addItems(addresses or ["(kein Netzwerk)"])
        if selected in addresses:
            self.address_combo.setCurrentText(selected)
        self.address_combo.blockSignals(False)
        self.port_value.setText(str(port))
        # Groups of four are easier to read and type; the copy button copies it without spaces.
        self.token_value.setText(" ".join(token[i:i + 4] for i in range(0, len(token), 4)))
        self.qr.set_data(uri)

    def set_settings(self, port: int, csv_path: str, clipboard: bool, notify: bool, startup: str) -> None:
        for widget, value in ((self.clipboard_check, clipboard), (self.notify_check, notify)):
            widget.blockSignals(True)
            widget.setChecked(value)
            widget.blockSignals(False)
        self.startup_label.setText(startup)
        self.port_spin.setValue(port)
        self.csv_label.setText(csv_path)

    def set_scans(self, scans: list[Scan]) -> None:
        """Newest first."""
        self.table.setRowCount(0)
        for scan in reversed(scans):
            self.add_scan(scan)

    def add_scan(self, scan: Scan) -> None:
        self.table.insertRow(0)
        received = scan.received_at
        when = "" if received == datetime.min else received.strftime(
            "%H:%M:%S" if received.date() == datetime.now().date() else "%d.%m.%Y %H:%M")
        values = [when, scan.tracking_number, CARRIER_NAMES.get(scan.carrier, scan.carrier), scan.device]
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column == 1:
                font = item.font()
                font.setFamily("Consolas")
                font.setBold(True)
                item.setFont(font)
            self.table.setItem(0, column, item)
        self.count_label.setText(str(self.table.rowCount()))

    def show_message(self, title: str, text: str) -> None:
        QMessageBox.warning(self, title, text)

    def bring_to_front(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_for_real(self) -> None:
        self._quitting = True
        self.close()

    # --- internals --------------------------------------------------------------------------

    def _copy_row(self, row: int) -> None:
        item = self.table.item(row, 1) if row >= 0 else None
        if item:
            self.copy_requested.emit(item.text())

    def _on_address_changed(self, text: str) -> None:
        if text and not text.startswith("("):
            self.address_selected.emit(text)

    def _choose_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "CSV-Datei wählen", self.csv_label.text(), "CSV-Dateien (*.csv)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if path:
            self.csv_path_change_requested.emit(path)

    def _confirm_new_token(self) -> None:
        answer = QMessageBox.question(
            self, "Neues Token erzeugen",
            "Bereits verbundene Handys können danach nicht mehr senden, bis sie neu verbunden "
            "werden. Fortfahren?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.new_token_requested.emit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._quitting:
            event.accept()
            return
        # Closing the window keeps the receiver running in the tray.
        event.ignore()
        self.hide()
        self.hidden_to_tray.emit()


def copy_to_clipboard(text: str) -> None:
    QGuiApplication.clipboard().setText(text)
