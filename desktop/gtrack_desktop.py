"""Launch the G-Track desktop receiver (window + tray icon).

--minimized   start in the tray
--background  no window or tray; what the scheduled task runs (see gtrack/autostart.py)
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from PyQt6.QtCore import QLockFile
from PyQt6.QtWidgets import QApplication, QMessageBox

from gtrack import autostart, background
from gtrack.app import GTrackApp
from gtrack.theme import app_stylesheet
from resource_utils import app_data_dir

log = logging.getLogger("gtrack")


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


def instance_lock() -> QLockFile:
    return QLockFile(str(app_data_dir() / "gtrack.lock"))


def run_background() -> int:
    lock = instance_lock()
    if not lock.tryLock(0):
        return 0  # the window or an earlier start is running; the task checks again later
    setup_logging()
    return background.run()


def main() -> int:
    if autostart.BACKGROUND_ARG in sys.argv:
        return run_background()

    setup_logging()
    set_windows_app_id()
    print("Open: http://localhost:8765/")
    app = QApplication(sys.argv)
    app.setApplicationName("G-Track Empfänger")
    app.setQuitOnLastWindowClosed(False)  # keeps running in the tray
    app.setStyleSheet(app_stylesheet())

    managed = autostart.task_installed()
    lock = instance_lock()
    if not lock.tryLock(100):
        # On the server the background copy holds the lock: end it and take over until closed.
        if not (managed and autostart.stop_task() and lock.tryLock(10_000)):
            QMessageBox.information(None, "G-Track Empfänger",
                                    "G-Track läuft bereits. Das Symbol ist im Infobereich der Taskleiste.")
            return 0
        log.info("Took over from the background task")

    controller = GTrackApp(app, start_minimized=autostart.MINIMIZED_ARG in sys.argv,  # noqa: F841
                           managed=managed)  # (keeps it alive)
    code = app.exec()
    if managed:
        lock.unlock()  # before the task starts, or it would see us still running and exit
        autostart.start_task()
        log.info("Handed back to the background task")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
