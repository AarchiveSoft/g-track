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
    # Live mode: these addresses (several: "a@x.ch, b@x.ch") get a copy of every customer email, with
    # the real recipients noted on top. Blank = no copies.
    mail_copy_to: str = ""
    mail_from: str = ""
    # Where customer replies go (the sender is usually a noreply address).
    mail_reply_to: str = ""
    # Emails go out once a day at this time (after work, so there is time to stop one in the app);
    # numbers assigned later go out at this time the next day.
    mail_send_time: str = "18:00"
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

    # --- Galaxus EDI (gtrack/edi.py, delr.py, ordp.py) --------------------------------------------
    # "local" = files are only written (and read from the local inbox), "test" = Galaxus's test
    # folders (PIT), "live" = the live folders. Applies to every Galaxus document.
    galaxus_target: str = "local"
    # Our supplier number at Galaxus (goes into every file name).
    galaxus_supplier_id: str = ""
    # Customer addresses (art_proto.p1_adress_id) of Digitec Galaxus AG: their orders get a DELR and
    # can be put into Galaxus parcels.
    # 26864 = customer no. 35902 (Zürich head office, delivery to the warehouses), 36747 = no. 45549 (Dintikon).
    galaxus_customer_ids: list[str] = field(default_factory=lambda: ["26864", "36747"])
    # Blank = the bundled Galaxus schema (assets/galaxus-xsd); set only to use a newer version.
    galaxus_xsd_path: str = ""
    # Blank = "galaxus" folder next to config.json: every sent and received file is kept there
    # (delr/, ordr/, ordp/), and in "local" mode orders are read from its inbox/ folder.
    galaxus_dir: str = ""

    # Dispatch notifications (DELR), queued when a tracking number is assigned. Off until set up.
    delr_enabled: bool = False
    # Sent this long after the assignment, so an undo can still stop it.
    delr_delay_minutes: int = 60

    # Incoming orders (ORDP): picked up, archived and announced; each one is confirmed (ORDR) at once.
    ordp_enabled: bool = False
    ordp_poll_minutes: int = 5
    # New orders are announced in the window, and by email to these addresses ("a@x.ch, b@x.ch").
    ordp_notify_email: str = ""
    # Cancellation requests and what was answered (gtrack/canp.py) go to these addresses.
    # Blank = ordp_notify_email.
    cancel_notify_email: str = ""

    # Orders entered in A3 by the A3 robot on VFS-01 (gtrack/a3entry.py, robot/). When on, new orders
    # go to the robot instead of the "please enter" email; the result goes to ordp_notify_email.
    a3_entry_enabled: bool = False
    # The robot's secret (header X-Auth-Token for /robot/...). Generated when the entry is switched on.
    a3_robot_token: str = ""
    # Windows user the robot runs as; A3 stores it as "last saved by" (finds half-finished orders).
    a3_robot_user: str = "gtrack.a3"
    # A3 address the orders are entered for: a1_adress_id of customer no. 35902 Digitec Galaxus AG
    # (its stored delivery address is the warehouse, its discount gives the prices).
    a3_entry_address_id: str = "26864"
    a3_entry_shipping: str = "DPD"
    a3_entry_note: str = "Auftrag per G-Track erfasst"

    # Invoices (INVO): every A3 invoice of a Galaxus order is sent invo_delay_minutes after it
    # appears (corrections in A3 until then are picked up). Off until set up.
    invo_enabled: bool = False
    invo_delay_minutes: int = 60
    invo_poll_minutes: int = 15
    # Only invoices dated from this day on ("2027-01-01"); blank = from the day INVO was switched on,
    # so older invoices (already sent on paper) never go out again.
    invo_start_date: str = ""
    # Us as invoice issuer: our own address in A3 (adresse.a1_adressnummer), read when sending.
    galaxus_issuer_address_number: str = "11960"
    # Galaxus needs our VAT number on every invoice (not stored in A3).
    galaxus_vat_id: str = "CHE-103.529.160 MWST"
    # Goes with the QR reference of each invoice, so Galaxus can pay it like the QR bill.
    galaxus_qr_iban: str = "CH36 3002 4016 1290 1020 4"

    sftp_host: str = "ftp.digitecgalaxus.ch"
    sftp_port: int = 22
    sftp_user: str = ""
    sftp_password: str = ""
    # The server's ssh-ed25519 key as published on Galaxus's "Transmission and file naming" page
    # (checked 2026-12-03). Connections are refused if the server shows a different key.
    sftp_host_key_sha256: str = "SHA256:gGWN84wwxwjN1/DxK/t/cdLy1FpoT+0gQjLVu7WhsUI"
    # dg2partner = from Galaxus to us, partner2dg = from us to Galaxus. Galaxus's standard folders;
    # "the paths may differ", so check them against the access data from the ticket.
    sftp_in_test_dir: str = "/OrderData_CH/Test/dg2partner/"
    sftp_in_live_dir: str = "/OrderData_CH/Live/dg2partner/"
    sftp_out_test_dir: str = "/OrderData_CH/Test/partner2dg/"
    sftp_out_live_dir: str = "/OrderData_CH/Live/partner2dg/"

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


# The GUI thread and HTTP worker threads (new user tokens) both save. Reentrant: save_fields loads,
# and loading can save a new token.
_save_lock = threading.RLock()


def save_config(config: Config, path: Path | None = None) -> None:
    path = path or config_file()
    with _save_lock:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(config), indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


def save_fields(config: Config, *names: str, path: Path | None = None) -> None:
    """Save only these fields; the rest of config.json stays as it is on disk. So a hand edit made
    while G-Track runs isn't overwritten by a setting changed in the window (the edit takes effect at
    the next start). Raises ConfigUnreadable for a broken file, which is then left alone."""
    path = path or config_file()
    with _save_lock:
        saved = load_config(path) if path.exists() else Config()
        for name in names:
            setattr(saved, name, getattr(config, name))
        save_config(saved, path)


def _legacy_token() -> str:
    try:
        return LEGACY_TOKEN_FILE.read_text(encoding="ascii").strip()
    except OSError:
        return ""
