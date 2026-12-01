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

    # Customer emails with the tracking link (gtrack/mail.py). Off until set up.
    mail_enabled: bool = False
    # True = every email goes only to mail_test_recipient (several: "a@x.ch, b@x.ch" in one text),
    # with the real recipients noted on top.
    mail_test_mode: bool = True
    mail_test_recipient: str = ""
    mail_from: str = ""
    # Where customer replies go (the sender is usually a noreply address).
    mail_reply_to: str = ""
    # Emails collected during the day go out at this time; later ones mail_delay_minutes after the
    # assignment. Until then they can be cancelled on the phone.
    mail_send_time: str = "17:00"
    mail_delay_minutes: int = 5
    # DPD service codes (3 digits in the label barcode) that count as DPD Classic, for orders whose
    # shipping method says neither "DPD CLASSIC" nor "DPD COMFORT". Empty = no email in that case.
    dpd_classic_service_codes: list[str] = field(default_factory=list)
    smtp_server: str = ""
    smtp_port: int = 587
    smtp_starttls: bool = True
    # Blank = no login (relay that accepts mail by the sender's IP address).
    smtp_user: str = ""
    smtp_password: str = ""
    # Name sent in the SMTP greeting (EHLO), e.g. the mail domain; blank = this PC's name.
    smtp_local_hostname: str = ""

    # Galaxus dispatch notifications (gtrack/delr.py). Off until set up.
    delr_enabled: bool = False
    # "local" = only write the XML files, "test" = upload to Galaxus's test folder (PIT), "live".
    delr_target: str = "local"
    # Customer addresses (art_proto.p1_adress_id) of Digitec Galaxus AG: their orders get a DELR and
    # can be put into Galaxus parcels.
    # 26864 = customer no. 35902 (Zürich head office, delivery to the warehouses), 36747 = no. 45549 (Dintikon).
    galaxus_customer_ids: list[str] = field(default_factory=lambda: ["26864", "36747"])
    # Our supplier number at Galaxus (goes into the file names).
    delr_supplier_id: str = ""
    # Sent this long after the assignment, so an undo can still stop it (Galaxus: within 24 h).
    delr_delay_minutes: int = 60
    # opentrans_2_1_DG_Subset.xsd from the Galaxus help center; required for "test" and "live".
    delr_xsd_path: str = ""
    # Blank = "delr" folder next to config.json. Every generated file is kept there.
    delr_archive_dir: str = ""
    sftp_host: str = "ftp.digitecgalaxus.ch"
    sftp_port: int = 22
    sftp_user: str = ""
    sftp_password: str = ""
    # The server's key, e.g. "SHA256:abc..."; uploads are refused until it is set (the log shows it).
    sftp_host_key_sha256: str = ""
    delr_test_dir: str = "/OrderData/Test/partner2dg/"
    delr_live_dir: str = "/OrderData/Live/partner2dg/"

    def csv_path(self) -> Path:
        return Path(self.output_file) if self.output_file else default_output_dir() / CSV_FILE_NAME


def new_token() -> str:
    return secrets.token_hex(12)


def config_file() -> Path:
    return app_data_dir() / "config.json"


class ConfigUnreadable(Exception):
    """config.json exists but isn't valid (e.g. a typo after editing it by hand)."""


def load_config(path: Path | None = None) -> Config:
    """Read the config, filling in defaults; creates and saves a token if none exists yet.

    Raises ConfigUnreadable for a broken file instead of starting with defaults: those would be saved
    over it, and the users, tokens and database login in it would be lost."""
    path = path or config_file()
    config = Config()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            known = {f.name for f in fields(Config)}
            config = Config(**{k: v for k, v in data.items() if k in known})
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            raise ConfigUnreadable(f"{path}: {exc}") from exc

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
