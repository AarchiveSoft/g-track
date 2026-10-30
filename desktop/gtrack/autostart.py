"""Start with Windows via the per-user Run key (no admin rights needed)."""

from __future__ import annotations

import sys
from pathlib import Path

try:
    import winreg
except ImportError:  # not on Windows
    winreg = None  # type: ignore[assignment]

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "G-Track"
MINIMIZED_ARG = "--minimized"


def supported() -> bool:
    return winreg is not None


def launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" {MINIMIZED_ARG}'
    # Source checkout: pythonw.exe avoids a console window.
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    script = Path(__file__).resolve().parent.parent / "gtrack_desktop.py"
    return f'"{pythonw}" "{script}" {MINIMIZED_ARG}'


def is_enabled() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, VALUE_NAME)
            return True
    except OSError:
        return False


def set_enabled(enabled: bool) -> None:
    if winreg is None:
        return
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
