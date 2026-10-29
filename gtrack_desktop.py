"""Launch the G-Track desktop receiver (window + tray icon). Pass --minimized to start in the tray."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from PyQt6.QtCore import QLockFile
from PyQt6.QtWidgets import QApplication, QMessageBox

from gtrack.app import GTrackApp
from gtrack.autostart import MINIMIZED_ARG
from gtrack.theme import app_stylesheet
from resource_utils import app_data_dir


def setup_logging() -> None:
    handler = RotatingFileHandler(app_data_dir() / "gtrack.log", maxBytes=1_000_000, backupCount=2,
                                  encoding="utf-8")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=[handler, logging.StreamHandler()] if sys.stderr else [handler],
    )


def set_windows_app_id() -> None:
    """Give the process its own taskbar identity, so Windows shows our icon instead of Python's."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GTrack.DesktopReceiver")


def main() -> int:
    setup_logging()
    set_windows_app_id()
    print("Open: http://localhost:8765/")
    app = QApplication(sys.argv)
    app.setApplicationName("G-Track Empfänger")
    app.setQuitOnLastWindowClosed(False)  # keeps running in the tray
    app.setStyleSheet(app_stylesheet())

    lock = QLockFile(str(app_data_dir() / "gtrack.lock"))
    if not lock.tryLock(100):
        QMessageBox.information(None, "G-Track Empfänger",
                                "G-Track läuft bereits. Das Symbol ist im Infobereich der Taskleiste.")
        return 0

    controller = GTrackApp(app, start_minimized=MINIMIZED_ARG in sys.argv)  # noqa: F841 (keeps it alive)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
