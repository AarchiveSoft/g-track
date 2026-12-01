"""Galaxus dispatch notifications (DELR, OpenTrans 2.1) for orders of Digitec Galaxus AG.

From 01.01.2027 Galaxus wants a dispatch notification for every delivery. When a tracking number is
assigned to an order of one of the Galaxus customer addresses (galaxus_customer_ids), a DELR is
queued, not sent: it goes out delr_delay_minutes later (Galaxus needs it within 24 h of dispatch),
so an undo on the phone can still cancel it.

Everything is decided again at sending, from fresh ERP data:
- The order must belong to a Galaxus customer address and carry a numeric Galaxus order ID in
  do_stamm.o1_referenz. Service/RMA orders ("SVC8318302") get no DELR (Galaxus rule).
- The tracking number must still be in the order (undone, or overwritten in the ERP → nothing sent).
- One DELR per order: DISPATCHNOTIFICATION_ID is our order number, which is also the number on the
  paper delivery note, and Galaxus never accepts an ID twice. An order with several parcels, or a
  parcel added after the DELR went out, is held for manual entry in the Partner Portal.
- Every item needs a GTIN (artikel.r2_ean_nummer) and a whole quantity; otherwise held.
Held and failed notifications are reported in the window (on_event) so they can be entered by hand.

delr_target: "local" only writes the XML files (to check them), "test" uploads to Galaxus's test
folder (PIT), "live" to the live folder. Every generated file is kept in the archive folder, and the
queue (delr_queue.json next to config.json) remembers sent orders for DELR_KEEP_DAYS.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import posixpath
import re
import threading
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Callable, Protocol

from .carriers import Carrier, detect_carrier
from .config import Config
from .orders import extract_numbers

log = logging.getLogger(__name__)

TICK_S = 30
RETRY_AFTER = timedelta(minutes=10)
# 10 min × 36 = 6 h of retries, well inside Galaxus's 24 h.
MAX_ATTEMPTS = 36
# Sent records are kept this long: they stop a second DELR for the same order (= same ID).
DELR_KEEP_DAYS = 400

OPENTRANS_NS = "http://www.opentrans.org/XMLSchema/2.1"
BMECAT_NS = "http://www.bmecat.org/bmecat/2005"

# G-Track carrier → Galaxus SHIPMENT_CARRIER (fixed list in the DELR spec). Anything else is held:
# a new carrier has to be agreed with the Galaxus Integration Manager first.
CARRIER_CODES: dict[Carrier, str] = {
    Carrier.POST: "swisspost",
    Carrier.DPD: "dpd",
}

TARGETS = ("local", "test", "live")

# Reasons a DELR is held instead of sent (shown in the window, in German, with the order number).
HELD_TEXT = {
    "no_order_id": "keine Galaxus-Bestellnummer im Feld Referenz",
    "unknown_carrier": "Versanddienst nicht für Galaxus zugeordnet",
    "several_parcels": "mehrere Pakete im Auftrag",
    "already_sent": "für diesen Auftrag wurde schon eine Versandmeldung gesendet",
    "no_items": "keine Artikel im Auftrag",
    "missing_gtin": "Artikel ohne EAN",
    "fractional_quantity": "Artikel mit nicht ganzzahliger Menge",
    "no_address": "Lieferadresse unvollständig",
    "invalid": "XML ungültig (Schema)",
    "no_supplier_id": "Galaxus-Lieferantennummer fehlt in der Konfiguration",
}


@dataclass(frozen=True)
class DelrAddress:
    name: str
    name2: str
    street: str
    zip_code: str
    city: str
    country_code: str  # ISO 3166 alpha-2, e.g. "CH"


@dataclass(frozen=True)
class DelrItem:
    supplier_pid: str  # our article number
    ean: str  # as stored in the ERP (EAN-13, UPC-12, ...)
    quantity: Decimal


@dataclass(frozen=True)
class DelrInfo:
    order_number: str
    customer_id: str  # art_proto.p1_adress_id
    reference: str  # do_stamm.o1_referenz: the Galaxus order ID
    tracking: str  # raw tracking cell
    address: DelrAddress
    items: tuple[DelrItem, ...] = ()


class DelrRepository(Protocol):
    def delr_info(self, order_number: str) -> DelrInfo | None: ...


class Uploader(Protocol):
    def upload(self, remote_dir: str, file_name: str, data: bytes) -> None:
        """Puts the file there completely or raises."""


# --- rules ------------------------------------------------------------------------------------

def gtin14(ean: str) -> str:
    """EAN-8/UPC-12/EAN-13/GTIN-14 → GTIN-14 (leading zeros), "" if it isn't one."""
    digits = (ean or "").strip()
    if not digits.isdigit() or len(digits) not in (8, 12, 13, 14):
        return ""
    return digits.zfill(14)


def galaxus_order_id(reference: str) -> str:
    """The Galaxus order ID from o1_referenz; "" for service/RMA references like "SVC8318302"."""
    reference = (reference or "").strip()
    return reference if reference.isdigit() else ""


def parcel_numbers(cell: str | None) -> list[str]:
    """Carrier tracking numbers in the cell (hand-typed notes and unknown formats left out)."""
    return [n for n in extract_numbers(cell) if detect_carrier(n) != Carrier.UNKNOWN]


def held_reason(info: DelrInfo, number: str) -> str:
    """Why this order can't get a DELR automatically ("" = it can)."""
    if not galaxus_order_id(info.reference):
        return "no_order_id"
    if detect_carrier(number) not in CARRIER_CODES:
        return "unknown_carrier"
    if len(set(parcel_numbers(info.tracking))) > 1:
        return "several_parcels"
    if not info.items:
        return "no_items"
    if any(not gtin14(item.ean) for item in info.items):
        return "missing_gtin"
    if any(item.quantity != item.quantity.to_integral_value() or item.quantity <= 0 for item in info.items):
        return "fractional_quantity"
    a = info.address
    if not (a.name and a.street and a.zip_code and a.city and a.country_code):
        return "no_address"
    return ""


# --- document ---------------------------------------------------------------------------------

def _timestamp(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%S")


def build_xml(info: DelrInfo, number: str, dispatched_at: datetime, generated_at: datetime) -> bytes:
    """The DISPATCHNOTIFICATION for one parcel, in the element order of Galaxus's example."""
    ET.register_namespace("", OPENTRANS_NS)
    ET.register_namespace("bmecat", BMECAT_NS)
    o = lambda tag: f"{{{OPENTRANS_NS}}}{tag}"  # noqa: E731
    b = lambda tag: f"{{{BMECAT_NS}}}{tag}"  # noqa: E731

    def sub(parent, tag, text=None):
        element = ET.SubElement(parent, tag)
        if text is not None:
            element.text = text
        return element

    root = ET.Element(o("DISPATCHNOTIFICATION"), {"version": "2.1"})
    header = sub(root, o("DISPATCHNOTIFICATION_HEADER"))
    sub(sub(header, o("CONTROL_INFO")), o("GENERATION_DATE"), _timestamp(generated_at))
    head = sub(header, o("DISPATCHNOTIFICATION_INFO"))
    sub(head, o("DISPATCHNOTIFICATION_ID"), info.order_number)
    sub(head, o("DISPATCHNOTIFICATION_DATE"), _timestamp(dispatched_at))
    party = sub(sub(head, o("PARTIES")), o("PARTY"))
    sub(party, o("PARTY_ROLE"), "delivery")
    address = sub(party, o("ADDRESS"))
    a = info.address
    sub(address, b("NAME"), a.name)
    if a.name2:
        sub(address, b("NAME2"), a.name2)
    sub(address, b("STREET"), a.street)
    sub(address, b("ZIP"), a.zip_code)
    sub(address, b("CITY"), a.city)
    sub(address, b("COUNTRY_CODED"), a.country_code)
    sub(head, o("SHIPMENT_ID"), number)
    sub(head, o("SHIPMENT_CARRIER"), CARRIER_CODES[detect_carrier(number)])

    items = sub(root, o("DISPATCHNOTIFICATION_ITEM_LIST"))
    order_id = galaxus_order_id(info.reference)
    for item in info.items:
        line = sub(items, o("DISPATCHNOTIFICATION_ITEM"))
        product = sub(line, o("PRODUCT_ID"))
        sub(product, b("SUPPLIER_PID"), item.supplier_pid)
        sub(product, b("INTERNATIONAL_PID"), gtin14(item.ean))
        sub(line, o("QUANTITY"), str(int(item.quantity)))
        sub(sub(line, o("ORDER_REFERENCE")), o("ORDER_ID"), order_id)

    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def file_name(supplier_id: str, info: DelrInfo, now: datetime) -> str:
    """GDELR_<SupplierId>_<OrderId>_<DeliveryNoteId>_<Timestamp>.xml (Galaxus file naming)."""
    return f"GDELR_{supplier_id}_{galaxus_order_id(info.reference)}_{info.order_number}_{now:%Y%m%d%H%M%S}.xml"


def validate(data: bytes, xsd_path: str) -> list[str]:
    """Schema errors against opentrans_2_1_DG_Subset.xsd; [] if valid."""
    from lxml import etree  # only needed when a schema is configured

    schema = etree.XMLSchema(etree.parse(xsd_path))
    document = etree.fromstring(data)
    if schema.validate(document):
        return []
    return [f"line {e.line}: {e.message}" for e in schema.error_log]


# --- transport --------------------------------------------------------------------------------

class HostKeyMismatch(Exception):
    pass


class SftpUploader:
    """Upload under a temporary name, check the size, then rename (Galaxus: never leave half files)."""

    def __init__(self, config: Config) -> None:
        self.config = config

    def upload(self, remote_dir: str, file_name: str, data: bytes) -> None:
        import paramiko  # only needed when uploading

        c = self.config
        transport = paramiko.Transport((c.sftp_host, c.sftp_port))
        try:
            transport.start_client(timeout=30)
            self._check_host_key(transport.get_remote_server_key())
            transport.auth_password(c.sftp_user, c.sftp_password)
            sftp = paramiko.SFTPClient.from_transport(transport)
            final = posixpath.join(remote_dir, file_name)
            temporary = final + ".part"
            with sftp.open(temporary, "wb") as remote:
                remote.write(data)
            size = sftp.stat(temporary).st_size
            if size != len(data):
                sftp.remove(temporary)
                raise OSError(f"upload incomplete: {size} of {len(data)} bytes")
            try:
                sftp.posix_rename(temporary, final)
            except OSError:  # server without the OpenSSH extension
                sftp.rename(temporary, final)
            sftp.close()
        finally:
            transport.close()

    def _check_host_key(self, key) -> None:
        fingerprint = "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")
        expected = self.config.sftp_host_key_sha256.strip()
        if not expected:
            raise HostKeyMismatch(f"sftp_host_key_sha256 is not set; the server's key is {fingerprint}. "
                                  "Check it and put it into config.json.")
        if fingerprint != expected:
            raise HostKeyMismatch(f"SFTP host key changed: got {fingerprint}, expected {expected}")


# --- queue ------------------------------------------------------------------------------------

@dataclass
class DelrRecord:
    """One assigned parcel. status: pending, sent, written (local only), held, cancelled, skipped, failed."""

    order_number: str
    tracking_number: str
    actor: str
    created_at: str
    send_at: str
    status: str = "pending"
    reason: str = ""
    attempts: int = 0
    file_name: str = ""
    sent_at: str = ""
    target: str = ""
    history: list[str] = field(default_factory=list)


class DelrQueue:
    """Thread-safe. `tick()` sends what is due; `start()` runs it in a background thread."""

    def __init__(self, config: Config, repository: DelrRepository, uploader: Uploader, path: Path,
                 archive_dir: Path, on_event: Callable[[str], None] = lambda text: None,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        self.config = config
        self._repository = repository
        self._uploader = uploader
        self._path = path
        self._archive_dir = archive_dir
        self._on_event = on_event
        self._clock = clock
        self._lock = threading.Lock()
        self._records: dict[tuple[str, str], DelrRecord] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._load()

    @property
    def enabled(self) -> bool:
        return self.config.delr_enabled

    @property
    def target(self) -> str:
        return self.config.delr_target if self.config.delr_target in TARGETS else "local"

    # --- requests from the API ---------------------------------------------------------------

    def request(self, order_number: str, tracking_number: str, actor: str) -> str:
        """A number was assigned. Queues a DELR if the order is Galaxus's; returns the record status
        ("" = not a Galaxus order or DELR off)."""
        if not self.enabled:
            return ""
        key = (order_number, tracking_number)
        now = self._clock()
        with self._lock:
            existing = self._records.get(key)
            if existing and existing.status in ("pending", "sent", "written", "held"):
                return existing.status
        try:
            info = self._repository.delr_info(order_number)
            if info is not None and not self._is_galaxus(info):
                return ""
        except Exception as exc:  # decided when sending
            log.warning("DELR check for order %s failed, deciding when sending: %s", order_number, exc)
        stamp = now.isoformat(timespec="seconds")
        record = DelrRecord(order_number, tracking_number, actor, created_at=stamp,
                            send_at=(now + timedelta(minutes=self.config.delr_delay_minutes)).isoformat(timespec="seconds"),
                            history=[f"{stamp} queued by {actor or '?'}"])
        with self._lock:
            self._records[key] = record
            self._save()
        log.info("DELR for %s in order %s queued for %s", tracking_number, order_number, record.send_at)
        return record.status

    def cancel(self, order_number: str, tracking_number: str) -> str:
        """The number was undone: a pending DELR is dropped. A sent one can't be taken back."""
        with self._lock:
            record = self._records.get((order_number, tracking_number))
            if record is None:
                return ""
            if record.status in ("pending", "held"):
                self._set(record, "cancelled", "undone")
                self._save()
                log.info("DELR for %s in order %s cancelled", tracking_number, order_number)
            elif record.status == "sent":
                self._on_event(f"Galaxus: Versandmeldung für Auftrag {order_number} ({tracking_number}) war "
                               f"schon gesendet – im Partner-Portal korrigieren.")
            return record.status

    def records(self) -> list[DelrRecord]:
        with self._lock:
            return sorted(self._records.values(), key=lambda r: r.created_at, reverse=True)

    # --- sending -----------------------------------------------------------------------------

    def tick(self) -> None:
        if not self.enabled:
            return
        now = self._clock()
        stamp = now.isoformat(timespec="seconds")
        due: dict[str, list[DelrRecord]] = {}
        with self._lock:
            for record in self._records.values():
                if record.status == "pending" and record.send_at <= stamp:
                    due.setdefault(record.order_number, []).append(record)
        for order_number, records in due.items():
            self._send_order(order_number, records, now)

    def _send_order(self, order_number: str, records: list[DelrRecord], now: datetime) -> None:
        try:
            info = self._repository.delr_info(order_number)
        except Exception as exc:
            log.warning("DELR for order %s: database unreachable, trying again: %s", order_number, exc)
            self._warn_if_late(records, now)
            return

        with self._lock:
            records = [r for r in records if r.status == "pending"]  # cancelled meanwhile
            if info is None or not self._is_galaxus(info):
                for record in records:
                    self._set(record, "skipped", "unknown_order" if info is None else "not_galaxus")
                self._save()
                return
            in_order = parcel_numbers(info.tracking)
            for record in records:
                if record.tracking_number not in in_order:
                    self._set(record, "cancelled", "not_in_order")
            records = [r for r in records if r.status == "pending"]
            already = any(r.order_number == order_number and r.status in ("sent", "written")
                          for r in self._records.values())
            self._save()
        if not records:
            return

        record = records[0]
        reason = "already_sent" if already else held_reason(info, record.tracking_number)
        if not reason and not self.config.delr_supplier_id.strip():
            reason = "no_supplier_id"
        data = b""
        name = ""
        if not reason:
            data = build_xml(info, record.tracking_number, dispatched_at=datetime.fromisoformat(record.created_at),
                             generated_at=now)
            name = file_name(self.config.delr_supplier_id.strip(), info, now)
            errors = self._validate(data)
            if errors:
                log.warning("DELR %s invalid:\n  %s", name, "\n  ".join(errors))
                reason = "invalid"
            self._archive(name, data)
        if reason:
            self._hold(records, reason)
            return

        target = self.target
        if target != "local":
            remote_dir = self.config.delr_test_dir if target == "test" else self.config.delr_live_dir
            try:
                self._uploader.upload(remote_dir, name, data)
            except Exception as exc:
                self._upload_failed(record, exc, now)
                return
        with self._lock:
            self._set(record, "written" if target == "local" else "sent", target)
            record.file_name, record.sent_at, record.target = name, now.isoformat(timespec="seconds"), target
            self._save()
        what = "geschrieben (nur lokal)" if target == "local" else ("an Galaxus-Test gesendet" if target == "test"
                                                                      else "an Galaxus gesendet")
        log.info("DELR %s for order %s %s", name, order_number, target)
        self._on_event(f"Galaxus: Versandmeldung für Auftrag {order_number} {what}")

    def _upload_failed(self, record: DelrRecord, exc: Exception, now: datetime) -> None:
        with self._lock:
            record.attempts += 1
            if record.attempts >= MAX_ATTEMPTS:
                self._set(record, "failed", str(exc)[:200])
            else:
                record.send_at = (now + RETRY_AFTER).isoformat(timespec="seconds")
            self._save()
        log.warning("DELR upload for order %s failed (attempt %d): %s", record.order_number, record.attempts, exc)
        if record.status == "failed" or record.attempts == 1:
            final = "endgültig – bitte im Partner-Portal erfassen" if record.status == "failed" else "wird wiederholt"
            self._on_event(f"Galaxus: Versandmeldung für Auftrag {record.order_number} nicht hochgeladen "
                           f"({final}): {exc}")

    def _hold(self, records: list[DelrRecord], reason: str) -> None:
        with self._lock:
            for record in records:
                self._set(record, "held", reason)
            self._save()
        order_number = records[0].order_number
        log.warning("DELR for order %s held: %s", order_number, reason)
        self._on_event(f"Galaxus: Versandmeldung für Auftrag {order_number} nicht automatisch gesendet – "
                       f"{HELD_TEXT.get(reason, reason)}. Bitte im Partner-Portal erfassen.")

    def _warn_if_late(self, records: list[DelrRecord], now: datetime) -> None:
        """Galaxus needs it within 24 h; say so once if the database has been unreachable for 12 h."""
        for record in records:
            if now - datetime.fromisoformat(record.created_at) > timedelta(hours=12) and record.reason != "late":
                with self._lock:
                    record.reason = "late"
                    self._save()
                self._on_event(f"Galaxus: Versandmeldung für Auftrag {record.order_number} seit 12 h offen "
                               f"(Datenbank nicht erreichbar).")

    # --- internals ---------------------------------------------------------------------------

    def _is_galaxus(self, info: DelrInfo) -> bool:
        return info.customer_id in {str(c).strip() for c in self.config.galaxus_customer_ids}

    def _validate(self, data: bytes) -> list[str]:
        xsd = self.config.delr_xsd_path.strip()
        if not xsd:
            if self.target != "local":
                return ["delr_xsd_path is not set: Galaxus files are only sent after a schema check"]
            return []
        try:
            return validate(data, xsd)
        except Exception as exc:
            return [f"schema check failed: {exc}"]

    def _archive(self, name: str, data: bytes) -> None:
        try:
            self._archive_dir.mkdir(parents=True, exist_ok=True)
            (self._archive_dir / name).write_bytes(data)
        except OSError as exc:
            log.warning("Could not archive %s: %s", name, exc)

    def _set(self, record: DelrRecord, status: str, reason: str) -> None:
        """Caller holds the lock."""
        record.status, record.reason = status, reason
        record.history.append(f"{self._clock().isoformat(timespec='seconds')} {status} {reason}".rstrip())

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            # Not starting empty silently: the sent records are what stops a second DELR per order.
            log.error("DELR queue %s unreadable: %s", self._path, exc)
            self._on_event(f"Galaxus: Versandmeldungs-Liste {self._path} unlesbar – bitte prüfen.")
            return
        cutoff = (self._clock() - timedelta(days=DELR_KEEP_DAYS)).isoformat(timespec="seconds")
        for item in data if isinstance(data, list) else []:
            try:
                record = DelrRecord(**item)
            except TypeError:
                continue
            if record.created_at >= cutoff:
                self._records[(record.order_number, record.tracking_number)] = record

    def _save(self) -> None:
        """Caller holds the lock."""
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(r) for r in self._records.values()], indent=1, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(self._path)

    def start(self) -> None:
        if self._thread:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="gtrack-delr", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(TICK_S):
            try:
                self.tick()
            except Exception:
                log.exception("DELR queue tick failed")


def describe(config: Config) -> str:
    """One line for the log / window: are Galaxus dispatch notifications on?"""
    if not config.delr_enabled:
        return "Galaxus-DELR: aus"
    return {"local": "Galaxus-DELR: nur lokal", "test": "Galaxus-DELR: Test (PIT)",
            "live": "Galaxus-DELR: live"}.get(config.delr_target, "Galaxus-DELR: nur lokal")
