"""Bridge between the HTTP worker threads and the Qt GUI thread."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal

from .store import Scan


class QtApiEvents(QObject):
    """Implements api.ApiEvents. The methods run on HTTP worker threads; Qt delivers the
    signals queued to slots on the GUI thread, so slots may touch widgets."""

    scan_signal = pyqtSignal(object, str)  # Scan, client address
    ping_signal = pyqtSignal(str)  # client address
    order_signal = pyqtSignal(str)  # human-readable description
    lost_signal = pyqtSignal(str)  # number overwritten in the ERP (watchdog)

    def scan_received(self, scan: Scan, client: str) -> None:
        self.scan_signal.emit(scan, client)

    def pinged(self, client: str) -> None:
        self.ping_signal.emit(client)

    def order_changed(self, text: str) -> None:
        self.order_signal.emit(text)

    def assignment_lost(self, text: str) -> None:
        self.lost_signal.emit(text)
