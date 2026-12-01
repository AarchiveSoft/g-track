"""'Benutzer verwalten': which logins are offered for pairing, their names and home locations."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .users import Location, UserSettings

COLUMNS = ["Anzeigen", "Login", "Name", "Standort", "Galaxus", "Handy"]
SHOW, LOGIN, NAME, LOCATION, GALAXUS, PAIRED = range(len(COLUMNS))
GALAXUS_CHOICES = [("–", ""), ("wählbar", "optional"), ("immer", "always")]


class UsersDialog(QDialog):
    def __init__(self, rows: list[UserSettings], locations: list[Location], note: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Benutzer verwalten")
        self.resize(760, 560)
        self._rows = rows
        self._locations = locations

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        hint = QLabel(
            "<b>Anzeigen</b>: nur angehakte Logins erscheinen auf der Kopplungsseite. Gemeinsame PCs "
            "wie <i>Frontdesk</i> abwählen.<br><b>Name</b>: leer lassen für den automatischen Namen (grau)."
            "<br><b>Standort</b>: die Person kann in der App nur zu diesem Standort umschalten; "
            "<i>alle</i> = Bern und Zürich.<br><b>Galaxus</b>: Galaxus-Pakete (mehrere Aufträge, eine "
            "Sendungsnummer) in der App. <i>immer</i> = immer da, <i>wählbar</i> = in den App-Einstellungen "
            "einschaltbar (Stellvertretung)."
        )
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        if note:
            warning = QLabel(note)
            warning.setProperty("status", "warning")
            warning.setWordWrap(True)
            layout.addWidget(warning)

        self.table = QTableWidget(len(rows), len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(NAME, QHeaderView.ResizeMode.Stretch)
        # Size hints of cell widgets don't count for ResizeToContents, so give the dropdown room.
        header.setSectionResizeMode(LOCATION, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(LOCATION, 130)
        header.setSectionResizeMode(GALAXUS, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(GALAXUS, 110)
        self.table.verticalHeader().setDefaultSectionSize(40)
        for index, row in enumerate(rows):
            self._fill_row(index, row)
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Speichern")
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText("Abbrechen")
        cancel.setObjectName("SecondaryButton")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _fill_row(self, index: int, row: UserSettings) -> None:
        show = QTableWidgetItem()
        show.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
        show.setCheckState(Qt.CheckState.Unchecked if row.hidden else Qt.CheckState.Checked)
        self.table.setItem(index, SHOW, show)

        self.table.setItem(index, LOGIN, QTableWidgetItem(row.login))

        name = QLineEdit(row.custom_name)
        name.setPlaceholderText(row.default_name)  # the automatic name, shown greyed out
        self.table.setCellWidget(index, NAME, name)

        location = QComboBox()
        location.addItem("alle", "")
        for loc in self._locations:
            location.addItem(loc.name, loc.id)
        location.setCurrentIndex(max(0, location.findData(row.location)))
        self.table.setCellWidget(index, LOCATION, location)

        galaxus = QComboBox()
        for label, value in GALAXUS_CHOICES:
            galaxus.addItem(label, value)
        galaxus.setCurrentIndex(max(0, galaxus.findData(row.galaxus)))
        self.table.setCellWidget(index, GALAXUS, galaxus)

        paired = QTableWidgetItem("gekoppelt" if row.paired else "–")
        paired.setToolTip("Für diese Person wurde schon ein QR-Code angezeigt.")
        self.table.setItem(index, PAIRED, paired)

    def result_rows(self) -> list[UserSettings]:
        result = []
        for index, row in enumerate(self._rows):
            name: QLineEdit = self.table.cellWidget(index, NAME)  # type: ignore[assignment]
            location: QComboBox = self.table.cellWidget(index, LOCATION)  # type: ignore[assignment]
            galaxus: QComboBox = self.table.cellWidget(index, GALAXUS)  # type: ignore[assignment]
            result.append(UserSettings(
                login=row.login,
                custom_name=name.text().strip(),
                default_name=row.default_name,
                hidden=self.table.item(index, SHOW).checkState() != Qt.CheckState.Checked,
                location=location.currentData() or "",
                paired=row.paired,
                galaxus=galaxus.currentData() or "",
            ))
        return result
