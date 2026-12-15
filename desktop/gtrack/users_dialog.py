"""'Benutzer verwalten': which logins are offered for pairing, their names and home locations, and
Galaxus access for people and for the locations' shared phones."""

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
        self.resize(760, 680)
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
            "<br>Die gemeinsamen Geräte der Standorte stehen unten."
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

        # Shared phones (paired to a location, not a person): only Galaxus applies to them.
        title = QLabel("<b>Gemeinsame Geräte (Standorte)</b>")
        layout.addWidget(title)
        self.location_table = QTableWidget(len(locations), 2)
        self.location_table.setHorizontalHeaderLabels(["Standort", "Galaxus"])
        self.location_table.verticalHeader().setVisible(False)
        self.location_table.setShowGrid(False)
        self.location_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.location_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.location_table.verticalHeader().setDefaultSectionSize(40)
        location_header = self.location_table.horizontalHeader()
        location_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        location_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.location_table.setColumnWidth(1, 110)
        for index, loc in enumerate(locations):
            self.location_table.setItem(index, 0, QTableWidgetItem(loc.name))
            self.location_table.setCellWidget(index, 1, _galaxus_combo(loc.galaxus))
        self.location_table.setFixedHeight(
            self.location_table.horizontalHeader().sizeHint().height() + 40 * len(locations) + 4)
        layout.addWidget(self.location_table)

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

        self.table.setCellWidget(index, GALAXUS, _galaxus_combo(row.galaxus))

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

    def result_location_galaxus(self) -> dict[str, str]:
        """Location id -> Galaxus access of its shared phone."""
        result = {}
        for index, loc in enumerate(self._locations):
            combo: QComboBox = self.location_table.cellWidget(index, 1)  # type: ignore[assignment]
            result[loc.id] = combo.currentData() or ""
        return result


def _galaxus_combo(current: str) -> QComboBox:
    combo = QComboBox()
    for label, value in GALAXUS_CHOICES:
        combo.addItem(label, value)
    combo.setCurrentIndex(max(0, combo.findData(current)))
    return combo
