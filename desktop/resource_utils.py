"""Resolve bundled assets and writable user-data paths for source runs and PyInstaller builds."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path


APP_NAME = "G-Track"


def bundle_root() -> Path:
    """Return PyInstaller's extraction root, or the source project directory."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent


def resource_path(relative_path: str | Path) -> Path:
    """Resolve a path against the asset root without checking whether it exists."""
    return bundle_root() / Path(relative_path)


def is_installed_build() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_data_dir() -> Path:
    """Return and create the application's data directory.

    The installed build uses ProgramData, so the background task (running as SYSTEM) and the
    window an admin opens share one config. Source runs use the developer's LOCALAPPDATA.
    """
    if is_installed_build():
        base = os.getenv("PROGRAMDATA") or r"C:\ProgramData"
    else:
        base = os.getenv("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_output_dir() -> Path:
    """Folder for TrackingNumbers.csv when none is set: next to the config when installed (SYSTEM
    has no desktop), otherwise ~/Desktop if it exists, else the user's home directory."""
    if is_installed_build():
        return app_data_dir()
    desktop = Path.home() / "Desktop"
    return desktop if desktop.exists() else Path.home()


def rewrite_qss_resource_urls(qss: str) -> str:
    """Replace relative assets/ URLs in Qt stylesheets with absolute asset paths."""
    pattern = re.compile(r"url\((['\"]?)(assets/[^)'\"\s]+)\1\)")

    def replace(match: re.Match[str]) -> str:
        absolute = resource_path(match.group(2)).resolve().as_posix()
        return f"url({absolute})"

    return pattern.sub(replace, qss)
