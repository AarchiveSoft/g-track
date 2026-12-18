"""Galaxus orders (ORDP in) and their order confirmation (ORDR out), OpenTrans 2.1.

Galaxus puts each order as GORDP_<SupplierId>_<OrderId>.xml into the dg2partner folder. Every
ordp_poll_minutes the inbox:
1. downloads each new file, keeps it in galaxus/ordp/ and remembers the order (galaxus_orders.json),
2. deletes it on the server (Galaxus wants that once it is imported) – only after step 1 is saved,
3. announces the order in the window and by email (ordp_notify_email), so it gets entered in A3 with
   the Galaxus order number in the Referenz field – or, with a3_entry_enabled, hands it to the A3
   robot (gtrack/a3entry.py), which enters it and sends the email with the result instead,
4. confirms it with a header-only ORDR (= everything as ordered), checked against the schema.

Cancellation requests (GCANP_…) lie in the same folder: they are fetched here too and handed to
gtrack/canp.py, which sends the alert.

The same order ID arriving again is archived but neither announced nor confirmed twice. In "local"
mode files are read from galaxus/inbox/ instead of the server, and ORDRs are only written to
galaxus/ordr/.
"""

from __future__ import annotations

import json
import logging
import threading
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from pathlib import Path
from typing import Callable, Protocol

from . import edi
from .canp import CANP_PREFIX
from .config import Config

log = logging.getLogger(__name__)

TICK_S = 30
RETRY_AFTER = timedelta(minutes=10)
# 10 min × 36 = 6 h of retries for an ORDR upload.
MAX_ATTEMPTS = 36
# Polls after failed logins get slower: Galaxus blocks an IP for 3 h after too many failed requests.
MAX_BACKOFF_FACTOR = 12
ORDER_KEEP_DAYS = 400
ORDP_PREFIX = "GORDP_"

HELD_TEXT = {
    "no_supplier_id": "Galaxus-Lieferantennummer fehlt in der Konfiguration",
    "invalid": "XML ungültig (Schema)",
    "unsafe_name": "Bestellnummer enthält unzulässige Zeichen",
}


class OrderParseError(Exception):
    pass


@dataclass(frozen=True)
class OrderAddress:
    name: str = ""
    name2: str = ""
    name3: str = ""
    department: str = ""
    street: str = ""
    zip_code: str = ""
    city: str = ""
    country_code: str = ""
    email: str = ""
    phone: str = ""

    def lines(self) -> list[str]:
        place = " ".join(p for p in (self.zip_code, self.city) if p)
        return [line for line in (self.name, self.name2, self.name3, self.department, self.street, place,
                                  self.country_code if self.country_code != "CH" else "") if line]


@dataclass(frozen=True)
class OrderItem:
    line_id: str
    supplier_pid: str = ""
    gtin: str = ""
    buyer_pid: str = ""
    description: str = ""
    quantity: Decimal = Decimal(0)
    unit: str = ""
    price: Decimal | None = None
    line_amount: Decimal | None = None
    delivery_date: str = ""


@dataclass(frozen=True)
class GalaxusOrder:
    order_id: str
    order_date: str
    order_type: str = ""
    currency: str = ""
    customer_type: str = ""
    delivery_type: str = ""
    saturday_delivery: bool = False
    collective_order: bool = False
    end_customer_reference: str = ""
    delivery_note_required: bool = False
    supplier_ref: str = ""
    delivery: OrderAddress = field(default_factory=OrderAddress)
    items: tuple[OrderItem, ...] = ()
    total_amount: Decimal | None = None


# --- reading ----------------------------------------------------------------------------------

_O = "{%s}" % edi.OPENTRANS_NS
_B = "{%s}" % edi.BMECAT_NS


def _text(parent, path: str) -> str:
    if parent is None:
        return ""
    element = parent.find(path.replace("o:", _O).replace("b:", _B))
    return (element.text or "").strip() if element is not None else ""


def _decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text) if text else None
    except InvalidOperation:
        return None


def _flag(text: str) -> bool:
    return text.lower() in ("true", "1")


def parse_order(data: bytes) -> GalaxusOrder:
    """The ORDER document; raises OrderParseError if it isn't one or has no order ID."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise OrderParseError(f"no XML: {exc}") from exc
    if root.tag != _O + "ORDER":
        raise OrderParseError(f"not an ORDER document: {root.tag}")
    info = root.find(f"{_O}ORDER_HEADER/{_O}ORDER_INFO")
    order_id = _text(info, "o:ORDER_ID")
    if not order_id:
        raise OrderParseError("ORDER_ID missing")

    delivery = OrderAddress()
    for party in (info.findall(f"{_O}PARTIES/{_O}PARTY") if info is not None else []):
        roles = {(r.text or "").strip() for r in party.findall(f"{_O}PARTY_ROLE")}
        if "delivery" in roles:
            a = party.find(f"{_O}ADDRESS")
            # Companies have a NAME; private customers only a contact (title, first name, name).
            contact = " ".join(p for p in (_text(a, "o:CONTACT_DETAILS/b:FIRST_NAME"),
                                           _text(a, "o:CONTACT_DETAILS/b:CONTACT_NAME")) if p)
            delivery = OrderAddress(
                name=_text(a, "b:NAME") or contact, name2=_text(a, "b:NAME2"), name3=_text(a, "b:NAME3"),
                department=_text(a, "b:DEPARTMENT"), street=_text(a, "b:STREET"), zip_code=_text(a, "b:ZIP"),
                city=_text(a, "b:CITY"), country_code=_text(a, "b:COUNTRY_CODED"), email=_text(a, "b:EMAIL"),
                phone=_text(a, "b:PHONE"))
            break

    items = []
    for item in root.findall(f"{_O}ORDER_ITEM_LIST/{_O}ORDER_ITEM"):
        product = item.find(f"{_O}PRODUCT_ID")
        gtin = ""
        if product is not None:
            pids = product.findall(f"{_B}INTERNATIONAL_PID")
            gtin = next(((p.text or "").strip() for p in pids if p.get("type", "gtin") == "gtin"), "")
        items.append(OrderItem(
            line_id=_text(item, "o:LINE_ITEM_ID"),
            supplier_pid=_text(product, "b:SUPPLIER_PID"),
            gtin=gtin,
            buyer_pid=_text(product, "b:BUYER_PID"),
            description=_text(product, "b:DESCRIPTION_SHORT"),
            quantity=_decimal(_text(item, "o:QUANTITY")) or Decimal(0),
            unit=_text(item, "b:ORDER_UNIT"),
            price=_decimal(_text(item, "o:PRODUCT_PRICE_FIX/b:PRICE_AMOUNT")),
            line_amount=_decimal(_text(item, "o:PRICE_LINE_AMOUNT")),
            delivery_date=_text(item, "o:DELIVERY_DATE/o:DELIVERY_START_DATE"),
        ))

    udx = info.find(f"{_O}HEADER_UDX") if info is not None else None
    return GalaxusOrder(
        order_id=order_id,
        order_date=_text(info, "o:ORDER_DATE"),
        order_type=root.get("type", ""),
        currency=_text(info, "b:CURRENCY"),
        customer_type=_text(udx, "o:UDX.DG.CUSTOMER_TYPE"),
        delivery_type=_text(udx, "o:UDX.DG.DELIVERY_TYPE"),
        saturday_delivery=_flag(_text(udx, "o:UDX.DG.SATURDAY_DELIVERY_ALLOWED")),
        collective_order=_flag(_text(udx, "o:UDX.DG.IS_COLLECTIVE_ORDER")),
        end_customer_reference=_text(udx, "o:UDX.DG.END_CUSTOMER_ORDER_REFERENCE"),
        delivery_note_required=_flag(_text(udx, "o:UDX.DG.PHYSICAL_DELIVERY_NOTE_REQUIRED")),
        supplier_ref=_text(info, "o:ORDER_PARTIES_REFERENCE/b:SUPPLIER_IDREF"),
        delivery=delivery,
        items=tuple(items),
        total_amount=_decimal(_text(root, "o:ORDER_SUMMARY/o:TOTAL_AMOUNT")),
    )


def archived_order(folder: Path, order_id: str) -> GalaxusOrder | None:
    """The order as received (galaxus/ordp/GORDP_*_<OrderId>*.xml, the latest copy), if it is there."""
    if not order_id or not edi.safe_name(order_id):
        return None
    files = sorted(folder.glob(f"GORDP_*_{order_id}*.xml"), key=lambda p: p.stat().st_mtime)
    for path in reversed(files):
        try:
            order = parse_order(path.read_bytes())
        except (OSError, OrderParseError):
            continue
        if order.order_id == order_id:
            return order
    return None


# --- order confirmation -----------------------------------------------------------------------

def build_ordr(order_id: str, now: datetime) -> bytes:
    """Header-only ORDERRESPONSE: the order is confirmed as ordered ("Minimum" in Galaxus's ORDR
    documentation). Without arrival dates the item list must be left out completely – Galaxus's
    test rejects an empty one, although their XSD requires it (see check_ordr)."""
    ET.register_namespace("", edi.OPENTRANS_NS)
    ET.register_namespace("bmecat", edi.BMECAT_NS)
    root = ET.Element(_O + "ORDERRESPONSE", {"version": "2.1"})
    info = ET.SubElement(ET.SubElement(root, _O + "ORDERRESPONSE_HEADER"), _O + "ORDERRESPONSE_INFO")
    ET.SubElement(info, _O + "ORDER_ID").text = order_id
    ET.SubElement(info, _O + "ORDERRESPONSE_DATE").text = now.strftime("%Y-%m-%dT%H:%M:%S")
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def check_ordr(config: Config, data: bytes) -> list[str]:
    """Schema check of an ORDR. Galaxus's XSD insists on ORDERRESPONSE_ITEM_LIST, their documentation
    and their test want it left out: everything else is checked against the XSD."""
    closing = b"</ORDERRESPONSE>"
    if b"ORDERRESPONSE_ITEM_LIST" not in data and data.rstrip().endswith(closing):
        data = data.rstrip()[:-len(closing)] + b"<ORDERRESPONSE_ITEM_LIST/>" + closing
    return edi.check(config, data)


def ordr_file_name(supplier_id: str, order_id: str, now: datetime) -> str:
    """GORDR_<SupplierId>_<OrderId>_<ConfirmationId>_<Timestamp>.xml; the confirmation ID is ours,
    one per order (the A3 order doesn't exist yet when the ORDR goes out)."""
    return f"GORDR_{supplier_id}_{order_id}_GT{order_id}_{now:%Y%m%d%H%M%S}.xml"


# --- notification -----------------------------------------------------------------------------

def _amount(value: Decimal | None) -> str:
    return f"{value:,.2f}".replace(",", "'") if value is not None else "–"


def order_summary(order: GalaxusOrder) -> str:
    """Plain-text overview for the notification email."""
    lines = [f"Galaxus-Bestellung {order.order_id} vom {order.order_date[:10]}", ""]
    lines += ["Lieferadresse:", *("  " + line for line in order.delivery.lines()), ""]
    notes = []
    if order.delivery_note_required:
        notes.append("Papier-Lieferschein verlangt")
    if order.collective_order:
        notes.append("Sammelbestellung")
    if order.saturday_delivery:
        notes.append("Samstagszustellung erlaubt")
    if order.delivery_type:
        notes.append({"direct_delivery": "Direktlieferung an Endkunde",
                      "warehouse_delivery": "Lieferung ins Galaxus-Lager"}.get(order.delivery_type,
                                                                                order.delivery_type))
    if order.end_customer_reference:
        notes.append(f"Endkunden-Referenz {order.end_customer_reference}")
    if notes:
        lines += ["Hinweise: " + ", ".join(notes), ""]
    lines.append("Positionen (Preise exkl. MWST):")
    for item in order.items:
        quantity = f"{item.quantity.normalize():f}"
        dates = f", Liefertermin {item.delivery_date[:10]}" if item.delivery_date else ""
        lines.append(f"  {item.line_id}. {quantity} × {item.supplier_pid or '?'} {item.description}".rstrip())
        lines.append(f"      EAN {item.gtin or '–'}, Galaxus-Nr. {item.buyer_pid or '–'}, "
                     f"Preis {_amount(item.price)}, Total {_amount(item.line_amount)}{dates}")
    lines += ["", f"Bestellwert {_amount(order.total_amount)} {order.currency} exkl. MWST".replace("  ", " "), "",
              f"In A3 erfassen mit Referenz {order.order_id}."]
    return "\n".join(lines)


def split_addresses(text: str) -> list[str]:
    return [a.strip() for a in text.replace(";", ",").split(",") if a.strip()]


class Sender(Protocol):
    def send(self, message: EmailMessage) -> dict: ...


class EntryHandover(Protocol):
    """The A3 entry queue (gtrack/a3entry.py)."""

    @property
    def enabled(self) -> bool: ...

    def add(self, order_id: str, file_name: str) -> None: ...


class CancelHandover(Protocol):
    """The cancellation alerts (gtrack/canp.py)."""

    def add(self, name: str, data: bytes) -> bool: ...

    def tick(self) -> None: ...


class Inbox(Protocol):
    """Where Galaxus's files come from."""

    def fetch(self) -> list[tuple[str, bytes]]: ...

    def remove(self, names: list[str]) -> None: ...


class SftpInbox:
    """The dg2partner folder. One connection per poll (Galaxus allows 5 at once)."""

    def __init__(self, config: Config, client: edi.SftpClient) -> None:
        self.config = config
        self._client = client

    def fetch(self) -> list[tuple[str, bytes]]:
        folder = edi.in_dir(self.config)
        with self._client.session() as session:
            names = [n for n in session.list_files(folder) if n.startswith((ORDP_PREFIX, CANP_PREFIX)) and n.endswith(".xml")]
            return [(name, session.read(folder, name)) for name in names]

    def remove(self, names: list[str]) -> None:
        if not names:
            return
        folder = edi.in_dir(self.config)
        with self._client.session() as session:
            for name in names:
                session.remove(folder, name)


class LocalInbox:
    """galaxus/inbox/ on this PC, for "local" mode: drop ORDP files there to try the flow."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def fetch(self) -> list[tuple[str, bytes]]:
        self.folder.mkdir(parents=True, exist_ok=True)
        return [(p.name, p.read_bytes()) for p in sorted(self.folder.glob("*.xml")) if p.is_file()]

    def remove(self, names: list[str]) -> None:
        for name in names:
            (self.folder / name).unlink(missing_ok=True)


# --- inbox ------------------------------------------------------------------------------------

@dataclass
class OrderRecord:
    """One received Galaxus order. ordr_status: pending, sent, written (local only), held, failed."""

    order_id: str
    file_name: str
    received_at: str
    order_date: str = ""
    delivery: str = ""
    item_count: int = 0
    total: str = ""
    warnings: list[str] = field(default_factory=list)
    ordr_status: str = "pending"
    ordr_reason: str = ""
    ordr_file: str = ""
    ordr_sent_at: str = ""
    ordr_due: str = ""
    attempts: int = 0
    notified: str = ""
    history: list[str] = field(default_factory=list)


class OrderInbox:
    """Thread-safe. `tick()` polls when due and confirms; `start()` runs it in a background thread."""

    def __init__(self, config: Config, uploader: edi.Uploader, path: Path, folder: Path,
                 sftp_inbox: Inbox, local_inbox: Inbox | None = None, sender: Sender | None = None,
                 entry: EntryHandover | None = None, cancels: CancelHandover | None = None,
                 on_event: Callable[[str], None] = lambda text: None,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        self.config = config
        self._uploader = uploader
        self._path = path
        self._folder = folder
        self._sftp_inbox = sftp_inbox
        self._local_inbox = local_inbox or LocalInbox(folder / "inbox")
        self._sender = sender
        self._entry = entry
        self._cancels = cancels
        self._on_event = on_event
        self._clock = clock
        self._lock = threading.Lock()
        self._poll_lock = threading.Lock()
        self._records: dict[str, OrderRecord] = {}
        self._next_poll: datetime | None = None
        self._failures = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._load()

    @property
    def enabled(self) -> bool:
        return self.config.ordp_enabled

    @property
    def inbox(self) -> Inbox:
        return self._local_inbox if edi.target(self.config) == "local" else self._sftp_inbox

    def records(self) -> list[OrderRecord]:
        with self._lock:
            return sorted(self._records.values(), key=lambda r: r.received_at, reverse=True)

    # --- polling -----------------------------------------------------------------------------

    def tick(self) -> None:
        if not self.enabled:
            return
        now = self._clock()
        if self._next_poll is None or now >= self._next_poll:
            self.poll()
        self._confirm_due(self._clock())
        if self._cancels is not None:
            self._cancels.tick()

    def poll(self) -> list[str]:
        """Fetches and imports new orders now; returns the new order IDs."""
        with self._poll_lock:
            now = self._clock()
            try:
                files = self.inbox.fetch()
            except Exception as exc:
                self._poll_failed(exc, now)
                return []
            if self._failures:
                self._on_event("Galaxus: Bestellungen werden wieder abgeholt.")
            self._failures = 0
            self._next_poll = now + timedelta(minutes=max(1, self.config.ordp_poll_minutes))

            new, done = [], []
            # Orders first: a cancellation may have arrived together with its order.
            for name, data in sorted(files, key=lambda f: f[0].upper().startswith(CANP_PREFIX)):
                if name.upper().startswith(CANP_PREFIX):
                    if self._cancels is not None and self._cancels.add(name, data):
                        done.append(name)
                    continue
                order_id = self._import(name, data, now)
                if order_id is not None:  # saved (or rejected and kept): may go from the server
                    done.append(name)
                    if order_id:
                        new.append(order_id)
            try:
                self.inbox.remove(done)
            except Exception as exc:  # imported already; removing is tried again next poll
                log.warning("Galaxus orders: could not remove %s from the inbox: %s", done, exc)
            return new

    def _poll_failed(self, exc: Exception, now: datetime) -> None:
        self._failures += 1
        factor = min(MAX_BACKOFF_FACTOR, self._failures)
        self._next_poll = now + timedelta(minutes=max(1, self.config.ordp_poll_minutes) * factor)
        log.warning("Galaxus orders: fetching failed (%d in a row): %s", self._failures, exc)
        if self._failures in (1, 6):
            self._on_event(f"Galaxus: Bestellungen konnten nicht abgeholt werden – {exc}")

    def _import(self, name: str, data: bytes, now: datetime) -> str | None:
        """Archives and records one file. Returns the new order ID, "" for a known or rejected file
        (handled, may be removed), None if it couldn't be saved (stays in the inbox)."""
        stamp = now.isoformat(timespec="seconds")
        try:
            order = parse_order(data)
        except OrderParseError as exc:
            if edi.archive(self._folder / "ordp" / "rejected", f"{now:%Y%m%d%H%M%S}_{name}", data) is None:
                return None
            log.warning("Galaxus order file %s rejected: %s", name, exc)
            self._on_event(f"Galaxus: Datei {name} ist keine lesbare Bestellung ({exc}) – "
                           f"abgelegt unter galaxus/ordp/rejected.")
            return ""

        with self._lock:
            known = self._records.get(order.order_id)
        archive_name = name if not known else f"{Path(name).stem}_{now:%Y%m%d%H%M%S}.xml"
        if edi.archive(self._folder / "ordp", archive_name, data) is None:
            return None
        if known:
            with self._lock:
                known.history.append(f"{stamp} received again as {archive_name}")
                self._save()
            log.info("Galaxus order %s received again (%s), not announced again", order.order_id, name)
            self._on_event(f"Galaxus: Bestellung {order.order_id} nochmals erhalten – bitte prüfen, ob sie "
                           f"geändert wurde (Datei galaxus/ordp/{archive_name}).")
            return ""

        warnings = self._validate(data)  # reported, but the order is taken anyway
        if warnings:
            log.warning("Galaxus order %s doesn't match the schema:\n  %s", order.order_id, "\n  ".join(warnings))
        record = OrderRecord(
            order_id=order.order_id, file_name=archive_name, received_at=stamp, order_date=order.order_date,
            delivery=", ".join(order.delivery.lines()), item_count=len(order.items),
            total=_amount(order.total_amount), warnings=warnings[:5], ordr_due=stamp,
            history=[f"{stamp} received {name}"])
        try:
            with self._lock:
                self._records[order.order_id] = record
                self._save()
        except OSError as exc:
            with self._lock:
                self._records.pop(order.order_id, None)
            log.error("Galaxus order %s could not be saved: %s", order.order_id, exc)
            return None
        log.info("Galaxus order %s received (%d items)", order.order_id, len(order.items))
        self._announce(order, record)
        return order.order_id

    def _announce(self, order: GalaxusOrder, record: OrderRecord) -> None:
        extra = " (Papier-Lieferschein verlangt)" if order.delivery_note_required else ""
        if self._entry is not None and self._entry.enabled:
            self._entry.add(order.order_id, record.file_name)
            self._on_event(f"Galaxus: neue Bestellung {order.order_id}, {len(order.items)} Position(en){extra} – "
                           f"wird vom A3-Roboter erfasst.")
            return
        self._on_event(f"Galaxus: neue Bestellung {order.order_id}, {len(order.items)} Position(en){extra} – "
                       f"in A3 erfassen mit Referenz {order.order_id}.")
        recipients = split_addresses(self.config.ordp_notify_email)
        if not recipients or self._sender is None:
            return
        message = EmailMessage()
        message["Subject"] = f"Neue Galaxus-Bestellung {order.order_id}"
        message["From"] = self.config.mail_from
        message["To"] = ", ".join(recipients)
        body = order_summary(order)
        if record.warnings:
            body += "\n\nAchtung, die Datei passt nicht zum Galaxus-Schema:\n" + "\n".join(record.warnings)
        message.set_content(body)
        try:
            self._sender.send(message)
        except Exception as exc:
            log.warning("Galaxus order %s: notification email failed: %s", order.order_id, exc)
            self._on_event(f"Galaxus: Mail zur Bestellung {order.order_id} nicht gesendet – {exc}")
            return
        with self._lock:
            record.notified = self._clock().isoformat(timespec="seconds")
            self._save()

    # --- confirming --------------------------------------------------------------------------

    def _confirm_due(self, now: datetime) -> None:
        stamp = now.isoformat(timespec="seconds")
        with self._lock:
            due = [r for r in self._records.values() if r.ordr_status == "pending" and r.ordr_due <= stamp]
        for record in due:
            self._confirm(record, now)

    def _confirm(self, record: OrderRecord, now: datetime) -> None:
        supplier = self.config.galaxus_supplier_id.strip()
        reason = ""
        if not supplier:
            reason = "no_supplier_id"
        elif not edi.safe_name(record.order_id):
            reason = "unsafe_name"
        data, name = b"", ""
        if not reason:
            data = build_ordr(record.order_id, now)
            name = ordr_file_name(supplier, record.order_id, now)
            errors = check_ordr(self.config, data)
            if errors:
                log.warning("ORDR %s invalid:\n  %s", name, "\n  ".join(errors))
                reason = "invalid"
            edi.archive(self._folder / "ordr", name, data)
        if reason:
            with self._lock:
                self._set(record, "held", reason)
                self._save()
            self._on_event(f"Galaxus: Auftragsbestätigung für Bestellung {record.order_id} nicht gesendet – "
                           f"{HELD_TEXT.get(reason, reason)}. Bitte im Partner-Portal bestätigen.")
            return

        target = edi.target(self.config)
        if target != "local":
            try:
                self._uploader.upload(edi.out_dir(self.config), name, data)
            except Exception as exc:
                self._upload_failed(record, exc, now)
                return
        with self._lock:
            self._set(record, "written" if target == "local" else "sent", target)
            record.ordr_file, record.ordr_sent_at = name, now.isoformat(timespec="seconds")
            self._save()
        log.info("ORDR %s for Galaxus order %s %s", name, record.order_id, target)

    def _upload_failed(self, record: OrderRecord, exc: Exception, now: datetime) -> None:
        with self._lock:
            record.attempts += 1
            if record.attempts >= MAX_ATTEMPTS:
                self._set(record, "failed", str(exc)[:200])
            else:
                record.ordr_due = (now + RETRY_AFTER).isoformat(timespec="seconds")
            self._save()
        log.warning("ORDR upload for Galaxus order %s failed (attempt %d): %s", record.order_id, record.attempts, exc)
        if record.ordr_status == "failed" or record.attempts == 1:
            final = ("endgültig – bitte im Partner-Portal bestätigen" if record.ordr_status == "failed"
                     else "wird wiederholt")
            self._on_event(f"Galaxus: Auftragsbestätigung für Bestellung {record.order_id} nicht hochgeladen "
                           f"({final}): {exc}")

    def _validate(self, data: bytes) -> list[str]:
        return edi.check(self.config, data)

    # --- internals ---------------------------------------------------------------------------

    def _set(self, record: OrderRecord, status: str, reason: str) -> None:
        """Caller holds the lock."""
        record.ordr_status, record.ordr_reason = status, reason
        record.history.append(f"{self._clock().isoformat(timespec='seconds')} ORDR {status} {reason}".rstrip())

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            # Not starting empty silently: the records stop a second announcement and ORDR per order.
            log.error("Galaxus order list %s unreadable: %s", self._path, exc)
            self._on_event(f"Galaxus: Bestellungsliste {self._path} unlesbar – bitte prüfen.")
            return
        cutoff = (self._clock() - timedelta(days=ORDER_KEEP_DAYS)).isoformat(timespec="seconds")
        for item in data if isinstance(data, list) else []:
            try:
                record = OrderRecord(**item)
            except TypeError:
                continue
            if record.received_at >= cutoff:
                self._records[record.order_id] = record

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
        self._thread = threading.Thread(target=self._run, name="gtrack-ordp", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None

    def _run(self) -> None:
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("Galaxus order inbox tick failed")
            if self._stop.wait(TICK_S):
                return


def describe(config: Config) -> str:
    """One line for the log / window: are Galaxus orders picked up?"""
    if not config.ordp_enabled:
        return "Galaxus-Bestellungen: aus"
    return {"local": "Galaxus-Bestellungen: nur lokal (Ordner galaxus/inbox)",
            "test": "Galaxus-Bestellungen: Test (PIT)", "live": "Galaxus-Bestellungen: live"}[edi.target(config)]
