"""Load and save the receiver settings as JSON in the user's app-data directory."""

from __future__ import annotations

import json
import logging
import os
import secrets
import threading
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from resource_utils import app_data_dir, default_output_dir

log = logging.getLogger(__name__)

DEFAULT_PORT = 8765
CSV_FILE_NAME = "TrackingNumbers.csv"

# Token file of the old PowerShell receiver; reused so already configured phones keep working.
LEGACY_TOKEN_FILE = Path(os.getenv("APPDATA") or Path.home()) / "TrackingScannerReceiver" / "token.txt"


@dataclass
class Config:
    port: int = DEFAULT_PORT
    # Shared secret the phone sends as X-Auth-Token. Generated on first start.
    token: str = ""
    # Blank = TrackingNumbers.csv on the desktop (installed: next to config.json).
    output_file: str = ""
    copy_to_clipboard: bool = True
    show_notifications: bool = True

    # Order database. Blank = built-in demo orders. Example: "DSN=MyErp;UID=...;PWD=..."
    db_connection: str = ""
    # True = read real orders but only print the UPDATE instead of running it.
    db_dry_run: bool = True
    # Orders invoiced within this many days are offered on the phone (newest first).
    order_lookback_days: int = 7
    # Width of do_stamm.o3_versand_tracking_nr; 0 = read it from the database.
    tracking_max_length: int = 0
    # Phone users: DB login -> {"name": friendly name, "token": personal token (created on pairing)}.
    # Without "name", "max.muster" is shown as "Max" and "f.mueller" as "F. Mueller".
    users: dict[str, dict[str, str]] = field(default_factory=dict)
    # Stock locations (art_proto.p2_lagerort) -> {"name": shown name, "token": shared-device token}.
    # A phone paired to a location lists that location's orders, regardless of who saved them.
    locations: dict[str, dict[str, str]] = field(default_factory=lambda: {
        "1": {"name": "Bern"},
        "2": {"name": "Zürich"},
    })
    # Internal pairing page at http://<server>:<port>/ (company network only).
    web_page: bool = True
    # DNS name the phones use to reach this PC, e.g. "gtrack.firma.local"; goes into every pairing
    # QR code. Blank = the name the pairing page was opened with, else the PC's IP address.
    server_name: str = ""

    def csv_path(self) -> Path:
        return Path(self.output_file) if self.output_file else default_output_dir() / CSV_FILE_NAME


def new_token() -> str:
    return secrets.token_hex(12)


def config_file() -> Path:
    return app_data_dir() / "config.json"


def load_config(path: Path | None = None) -> Config:
    """Read the config, filling in defaults; creates and saves a token if none exists yet."""
    path = path or config_file()
    config = Config()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            known = {f.name for f in fields(Config)}
            config = Config(**{k: v for k, v in data.items() if k in known})
        except (OSError, ValueError, TypeError) as exc:
            log.warning("Config %s unreadable, using defaults: %s", path, exc)

    if not config.token:
        config.token = _legacy_token() or new_token()
        save_config(config, path)
    return config


# The GUI thread and HTTP worker threads (new user tokens) both save.
_save_lock = threading.Lock()


def save_config(config: Config, path: Path | None = None) -> None:
    path = path or config_file()
    with _save_lock:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(config), indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


def _legacy_token() -> str:
    try:
        return LEGACY_TOKEN_FILE.read_text(encoding="ascii").strip()
    except OSError:
        return ""
