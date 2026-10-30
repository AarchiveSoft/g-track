"""Wire config, storage, HTTP server, main window and tray icon together."""

from __future__ import annotations

import errno
import logging
import os
import subprocess
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QTimer
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from resource_utils import resource_path

from . import autostart
from .api import Api
from .config import Config, load_config, new_token, save_config
from .database import DemoOrderRepository, SqlAnywhereOrderRepository
from .main_window import MainWindow, copy_to_clipboard
from .orders import OrderService
from .pairing import computer_name, local_ipv4_addresses, pairing_uri
from .receiver import QtApiEvents
from .server import ReceiverServer
from .store import Scan, ScanStore
from .users import UserDirectory
from .users_dialog import UsersDialog
from .watchdog import AssignmentWatchdog

log = logging.getLogger(__name__)

ADDRESS_REFRESH_MS = 30_000


class GTrackApp(QObject):
    def __init__(self, app: QApplication, start_minimized: bool) -> None:
        super().__init__()
        self.app = app
        self.config: Config = load_config()
        self.store = ScanStore(self.config.csv_path())
        c = self.config
        repository = SqlAnywhereOrderRepository(c.db_connection) if c.db_connection else DemoOrderRepository()
        self.orders = OrderService(repository, c.db_dry_run, c.order_lookback_days, c.tracking_max_length)
        self.users = UserDirectory(c, lambda: save_config(c))
        self.events = QtApiEvents()
        self.watchdog = AssignmentWatchdog(self.orders, on_lost=self._report_lost)
        # The Api reads config.token on every request, so token changes apply at once.
        self.api = Api(c, self.store, self.orders, self.users, self.events,
                       default_host=lambda: self.selected_address, watchdog=self.watchdog)
        self.server = ReceiverServer(self.api)
        self.addresses: list[str] = []
        self.selected_address = ""
        self._tray_hint_shown = False

        self.icon = QIcon(str(resource_path("assets/icons/icon.ico")))
        self.window = MainWindow()
        self.tray = self._build_tray()
        self._connect()

        self.window.set_scans(self.store.recent())
        self._show_db_mode()
        self._refresh_settings()
        self._refresh_addresses()
        self._start_server(self.config.port)

        self._address_timer = QTimer(self)
        self._address_timer.timeout.connect(self._refresh_addresses)
        self._address_timer.start(ADDRESS_REFRESH_MS)

        self.watchdog.start()
        self.tray.show()
        if not start_minimized:
            self.window.show()

    # --- setup ------------------------------------------------------------------------------

    def _build_tray(self) -> QSystemTrayIcon:
        tray = QSystemTrayIcon(self.icon, self)
        tray.setToolTip("G-Track Empfänger")
        menu = QMenu()
        for text, slot in (("Öffnen", self.window.bring_to_front), ("CSV öffnen", self._open_csv)):
            action = QAction(text, menu)
            action.triggered.connect(slot)
            menu.addAction(action)
        menu.addSeparator()
        quit_action = QAction("Beenden", menu)
        quit_action.triggered.connect(self.quit)
        menu.addAction(quit_action)
        tray.setContextMenu(menu)
        self._tray_menu = menu  # keep a reference; Qt does not own it
        tray.activated.connect(self._on_tray_activated)
        return tray

    def _connect(self) -> None:
        self.events.scan_signal.connect(self._on_scan)
        self.events.ping_signal.connect(self._on_ping)
        self.events.order_signal.connect(self._on_order_changed)
        self.events.lost_signal.connect(self._on_assignment_lost)
        w = self.window
        w.copy_requested.connect(copy_to_clipboard)
        w.open_csv_requested.connect(self._open_csv)
        w.open_folder_requested.connect(self._open_folder)
        w.port_change_requested.connect(self._change_port)
        w.csv_path_change_requested.connect(self._change_csv_path)
        w.new_token_requested.connect(self._regenerate_token)
        w.address_selected.connect(self._select_address)
        w.clipboard_toggled.connect(lambda on: self._update_config(copy_to_clipboard=on))
        w.notifications_toggled.connect(lambda on: self._update_config(show_notifications=on))
        w.autostart_toggled.connect(self._set_autostart)
        w.hidden_to_tray.connect(self._on_hidden_to_tray)
        w.manage_users_requested.connect(self._manage_users)

    # --- receiver events (GUI thread) -------------------------------------------------------

    def _on_scan(self, scan: Scan, client: str) -> None:
        self.window.add_scan(scan)
        self._mark_contact(scan.device or client)
        if self.config.copy_to_clipboard:
            copy_to_clipboard(scan.tracking_number)
        if self.config.show_notifications:
            suffix = " · in Zwischenablage" if self.config.copy_to_clipboard else ""
            self.tray.showMessage("Neue Sendungsnummer", f"{scan.tracking_number}{suffix}",
                                  self.icon, 4000)

    def _on_ping(self, client: str) -> None:
        self._mark_contact(client)
        self.tray.showMessage("G-Track", f"Verbindungstest von {client} erfolgreich", self.icon, 3000)

    def _on_order_changed(self, text: str) -> None:
        self.window.add_activity(text)
        if self.config.show_notifications:
            self.tray.showMessage("G-Track", text, self.icon, 4000)

    def _report_lost(self, order_number: str, tracking_number: str, actor: str) -> None:
        # Runs on the watchdog thread; the signal hands it to the GUI thread.
        self.events.assignment_lost(
            f"{tracking_number} ist nicht mehr in Auftrag {order_number} (zugeordnet von {actor}) – "
            f"im ERP überschrieben? Auftrag schliessen und in der App erneut zuordnen.")

    def _on_assignment_lost(self, text: str) -> None:
        self.window.add_activity(text, warning=True)
        # Always shown, also with notifications off: this needs someone to act.
        self.tray.showMessage("G-Track: Nummer überschrieben", text, QSystemTrayIcon.MessageIcon.Warning, 10000)

    def _mark_contact(self, who: str) -> None:
        self.window.set_last_contact(f"Letzter Kontakt {datetime.now():%H:%M:%S} · {who}")

    # --- user actions -----------------------------------------------------------------------

    def _start_server(self, port: int) -> bool:
        try:
            self.server.start(port)
        except OSError as exc:
            log.error("Cannot listen on port %s: %s", port, exc)
            reason = ("bereits belegt (läuft G-Track oder das alte Skript schon?)"
                      if exc.errno in (errno.EADDRINUSE, 10048) else str(exc))
            self.window.set_listen_error(port, reason)
            return False
        self.window.set_listening(port)
        return True

    def _change_port(self, port: int) -> None:
        if port == self.config.port and self.server.running:
            return
        old = self.config.port
        if self._start_server(port):
            self._update_config(port=port)
            self._refresh_pairing()
        else:
            self.window.show_message("Port nicht verfügbar", f"Port {port} ist belegt. Es bleibt Port {old}.")
            self._start_server(old)
            self._refresh_settings()

    def _change_csv_path(self, path: str) -> None:
        self._update_config(output_file=path)
        self.store.change_path(Path(path))
        self.window.set_scans(self.store.recent())
        self._refresh_settings()

    def _regenerate_token(self) -> None:
        self._update_config(token=new_token())
        self._refresh_pairing()

    def _select_address(self, address: str) -> None:
        self.selected_address = address
        self._refresh_pairing()

    def _set_autostart(self, enabled: bool) -> None:
        try:
            autostart.set_enabled(enabled)
        except OSError as exc:
            self.window.show_message("Autostart", f"Autostart konnte nicht geändert werden: {exc}")
        self._refresh_settings()

    def _manage_users(self) -> None:
        # Logins from the database (last 180 days) plus the ones already configured.
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            logins = self.api.recent_logins()
        finally:
            QApplication.restoreOverrideCursor()
        note = "" if logins else ("Datenbank nicht erreichbar oder Demo-Modus: es werden nur bereits "
                                  "eingetragene Benutzer angezeigt.")
        dialog = UsersDialog(self.users.settings_rows(logins), self.users.locations(), note, self.window)
        if dialog.exec():
            self.users.apply_settings(dialog.result_rows())

    def _open_csv(self) -> None:
        path = self.store.path
        if path.exists():
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            self.window.show_message("CSV öffnen", "Es wurde noch keine Nummer empfangen.")

    def _open_folder(self) -> None:
        path = self.store.path
        if path.exists():
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            os.startfile(path.parent)  # type: ignore[attr-defined]

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.window.bring_to_front()

    def _on_hidden_to_tray(self) -> None:
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self.tray.showMessage("G-Track läuft weiter",
                                  "Der Empfänger bleibt im Infobereich aktiv. Beenden über das Tray-Menü.",
                                  self.icon, 4000)

    def quit(self) -> None:
        self.watchdog.stop()
        self.server.stop()
        self.tray.hide()
        self.window.quit_for_real()
        self.app.quit()

    # --- helpers ----------------------------------------------------------------------------

    def _update_config(self, **changes) -> None:
        for key, value in changes.items():
            setattr(self.config, key, value)
        save_config(self.config)

    def _show_db_mode(self) -> None:
        if not self.config.db_connection:
            text, status = "Demo-Aufträge (keine Datenbank eingerichtet)", "warning"
        elif self.orders.dry_run:
            text, status = "Datenbank: Testmodus – Änderungen werden nur angezeigt", "warning"
        else:
            text, status = "Datenbank: live", "ok"
        self.window.set_db_mode(text, status)

    def _refresh_settings(self) -> None:
        c = self.config
        self.window.set_settings(c.port, str(c.csv_path()), c.copy_to_clipboard, c.show_notifications,
                                 autostart.is_enabled(), autostart.supported())

    def _refresh_addresses(self) -> None:
        addresses = local_ipv4_addresses()
        if addresses == self.addresses:
            return
        self.addresses = addresses
        if self.selected_address not in addresses:
            self.selected_address = addresses[0] if addresses else ""
        self._refresh_pairing()

    def _refresh_pairing(self) -> None:
        c = self.config
        uri = pairing_uri(self.selected_address, c.port, c.token, computer_name())
        web_url = f"http://{self.selected_address}:{c.port}/" if c.web_page and self.selected_address else ""
        self.window.set_pairing(self.addresses, self.selected_address, c.port, c.token, uri, web_url)
