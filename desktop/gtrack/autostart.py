"""Start with Windows through the scheduled task the installer registers.

The task runs "GTrack.exe --background" as SYSTEM at boot and every 5 minutes, so the receiver
also runs when nobody is signed in; a start while a copy is already running exits at once.
Only one process can own the port and the data files, so the window takes over from the
background copy while it is open and hands back when it is closed.
"""

from __future__ import annotations

import logging
import subprocess
import sys

log = logging.getLogger(__name__)

TASK_NAME = "G-Track"
BACKGROUND_ARG = "--background"
MINIMIZED_ARG = "--minimized"


def _schtasks(*args: str) -> bool:
    if sys.platform != "win32":
        return False
    try:
        result = subprocess.run(["schtasks", *args], capture_output=True, encoding="oem", errors="replace",
                                timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("schtasks %s failed: %s", " ".join(args), exc)
        return False
    if result.returncode != 0:
        log.info("schtasks %s: %s", " ".join(args), (result.stderr or result.stdout).strip())
    return result.returncode == 0


def task_installed() -> bool:
    """True on the server where the installer set up the background task."""
    return _schtasks("/Query", "/TN", TASK_NAME)


def stop_task() -> bool:
    return _schtasks("/End", "/TN", TASK_NAME)


def start_task() -> bool:
    return _schtasks("/Run", "/TN", TASK_NAME)
