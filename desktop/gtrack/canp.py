"""Cancellation requests from Galaxus (CANP, OpenTrans CANCELREQUEST): alert by email.

Nobody watches the Partner Portal, so this email is the only notice. OrderInbox hands over every
GCANP_<SupplierId>_<OrderId>_<Timestamp>.xml. Each one is kept in galaxus/canp/, remembered in
galaxus_cancellations.json and then mailed to ordp_notify_email. A failed email is repeated until it
goes out, also across restarts. A file that can't be read is mailed too, with the file attached.

The email says what Galaxus wants to cancel and how far the order is in A3. An order that is
cancelled completely and still waits for the A3 robot is taken out of its queue. Nothing else is
changed in A3, and nothing is answered to Galaxus: accepting or refusing is done in the Partner
Portal.

Galaxus only sends these files if the document "CANP" is switched on for us.
"""

from __future__ import annotations

import json
import logging
import threading
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from html import escape
from pathlib import Path
from typing import Callable, Protocol

from . import edi
from .config import Config

log = logging.getLogger(__name__)

CANP_PREFIX = "GCANP_"
MAIL_RETRY = timedelta(minutes=5)
KEEP_DAYS = 400

_O = "{%s}" % edi.OPENTRANS_NS
_B = "{%s}" % edi.BMECAT_NS
# do_stamm.o1_status → what it means for a cancellation.
_STATUS = {"a": "Auftragsbestätigung, noch nicht geliefert", "l": "bereits geliefert (Lieferschein)",
           "f": "bereits verrechnet (Rechnung)"}


class CancelParseError(Exception):
    pass


@dataclass(frozen=True)
class CancelItem:
    line_id: str
    article: str
    quantity: Decimal


@dataclass(frozen=True)
class CancelRequest:
    order_id: str
    date: str
    items: tuple[CancelItem, ...]


def _text(parent, *path: str) -> str:
    for tag in path:
        parent = parent.find(tag) if parent is not None else None
    return (parent.text or "").strip() if parent is not None else ""


def parse_cancel(data: bytes) -> CancelRequest:
    """The CANCELREQUEST document; raises CancelParseError if anything needed is missing."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise CancelParseError(f"kein XML: {exc}") from exc
    if root.tag != _O + "CANCELREQUEST":
        raise CancelParseError(f"kein CANCELREQUEST: {root.tag}")
    info = root.find(f"{_O}CANCELREQUEST_HEADER/{_O}CANCELREQUEST_INFO")
    order_id = _text(info, _O + "ORDER_ID")
    if not order_id:
        raise CancelParseError("ORDER_ID fehlt")
    items = []
    for item in root.findall(f"{_O}CANCELREQUEST_ITEM_LIST/{_O}CANCELREQUEST_ITEM"):
        try:
            quantity = Decimal(_text(item, _O + "QUANTITY"))
        except InvalidOperation as exc:
            raise CancelParseError("ungültige Menge") from exc
        if not quantity.is_finite():
            raise CancelParseError("ungültige Menge")
        items.append(CancelItem(_text(item, _O + "LINE_ITEM_ID"),
                                _text(item, _O + "PRODUCT_ID", _B + "SUPPLIER_PID"), quantity))
    if not items:
        raise CancelParseError("keine Positionen")
    return CancelRequest(order_id, _text(info, _O + "CANCELREQUEST_DATE"), tuple(items))


def cancels_everything(request: CancelRequest, order) -> bool:
    """Whether the request covers the full quantity of every line of the order (GalaxusOrder)."""
    if order is None or not order.items:
        return False
    cancelled: Counter = Counter()
    for item in request.items:
        cancelled[item.line_id] += item.quantity
    return all(cancelled[i.line_id] >= i.quantity for i in order.items)


class A3Orders(Protocol):
    def entry_orders_with_reference(self, reference: str, customer_id: str) -> list[str]: ...

    def entered_order(self, order_number: str): ...


class RobotQueue(Protocol):
    def cancel(self, order_id: str) -> str: ...


class Sender(Protocol):
    def send(self, message: EmailMessage) -> dict: ...


@dataclass
class CancelRecord:
    file_name: str  # as received
    archive_name: str  # in galaxus/canp/
    received_at: str
    order_id: str = ""  # "" = file not readable
    error: str = ""
    robot: str = ""  # see EntryQueue.cancel
    mailed_at: str = ""
    mail_attempts: int = 0
    mail_due: str = ""


class CancelAlerts:
    """add() and tick() are both called by OrderInbox, on its thread."""

    def __init__(self, config: Config, repository: A3Orders, path: Path, folder: Path,
                 find_order: Callable[[str], object], sender: Sender | None = None,
                 entry: RobotQueue | None = None, on_event: Callable[[str], None] = lambda text: None,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        self.config = config
        self._repository = repository
        self._path = path
        self._folder = folder
        self._find_order = find_order
        self._sender = sender
        self._entry = entry
        self._on_event = on_event
        self._clock = clock
        self._lock = threading.Lock()
        self._records: list[CancelRecord] = []
        self._load()

    def records(self) -> list[CancelRecord]:
        with self._lock:
            return list(self._records)

    def add(self, name: str, data: bytes) -> bool:
        """Keeps one file. False if that failed: it must then stay in the inbox."""
        now = self._clock()
        with self._lock:
            same = [r for r in self._records if r.file_name == name]
        for record in same:  # removing it from the server failed last time
            if self._read(record) == data:
                return True
        archive_name = name if not same else f"{Path(name).stem}_{now:%Y%m%d%H%M%S%f}.xml"
        if edi.archive(self._folder, archive_name, data) is None:
            return False
        stamp = now.isoformat(timespec="seconds")
        record = CancelRecord(name, archive_name, stamp, mail_due=stamp)
        request = None
        try:
            request = parse_cancel(data)
            record.order_id = request.order_id
        except CancelParseError as exc:
            record.error = str(exc)
        try:
            with self._lock:
                self._records.append(record)
                self._save()
        except OSError as exc:
            with self._lock:
                self._records.remove(record)
            log.error("Galaxus cancellation %s could not be saved: %s", name, exc)
            return False

        if request is None:
            log.warning("Galaxus cancellation %s unreadable: %s", name, record.error)
            self._on_event(f"Galaxus: Stornierung {name} ist nicht lesbar ({record.error}) – "
                           "bitte im Partner-Portal prüfen.")
            return True
        log.info("Galaxus cancellation for order %s received (%s)", request.order_id, name)
        if self._entry is not None and cancels_everything(request, self._find_order(request.order_id)):
            record.robot = self._entry.cancel(request.order_id)
            with self._lock:
                self._save()
        self._on_event(f"Galaxus: Stornierung für Bestellung {request.order_id} erhalten – bitte sofort prüfen.")
        return True

    def tick(self) -> None:
        stamp = self._clock().isoformat(timespec="seconds")
        with self._lock:
            due = [r for r in self._records if not r.mailed_at and r.mail_due <= stamp]
        recipients = [a.strip() for a in self.config.ordp_notify_email.replace(";", ",").split(",") if a.strip()]
        if not due or not recipients or self._sender is None:
            return
        for record in due:
            self._mail(record, recipients)

    def _mail(self, record: CancelRecord, recipients: list[str]) -> None:
        now = self._clock()
        try:
            message = self._message(record, recipients)
            refused = self._sender.send(message) or {}
            if refused:
                log.warning("Galaxus cancellation %s: the mail server refused %s", record.file_name, list(refused))
        except Exception as exc:
            with self._lock:
                record.mail_attempts += 1
                record.mail_due = (now + MAIL_RETRY).isoformat(timespec="seconds")
                self._save()
            log.warning("Galaxus cancellation %s: mail failed (%d): %s", record.file_name, record.mail_attempts, exc)
            if record.mail_attempts == 1:
                self._on_event(f"Galaxus: Mail zur Stornierung {record.order_id or record.file_name} nicht gesendet "
                               f"(wird wiederholt) – {exc}")
            return
        with self._lock:
            record.mailed_at = now.isoformat(timespec="seconds")
            self._save()
        log.info("Galaxus cancellation %s mailed", record.file_name)

    def _message(self, record: CancelRecord, recipients: list[str]) -> EmailMessage:
        data = self._read(record)
        request = parse_cancel(data) if data is not None and record.order_id else None
        if request is None:
            subject, text, html = render_unreadable(record)
        else:
            subject, text, html = render(request, self._find_order(request.order_id), self._a3_state(request.order_id),
                                         record.robot)
        message = EmailMessage()
        message["Subject"], message["From"] = subject, self.config.mail_from
        message["To"] = ", ".join(recipients)
        message["X-Priority"], message["Importance"] = "1", "high"
        message.set_content(text)
        message.add_alternative(html, subtype="html")
        if data is not None:
            message.add_attachment(data, maintype="application", subtype="xml", filename=record.file_name)
        return message

    def _a3_state(self, order_id: str) -> list[tuple[str, str]] | None:
        """(A3 number, status) of every document with this reference; None if A3 can't be read."""
        try:
            numbers = self._repository.entry_orders_with_reference(order_id, self.config.a3_entry_address_id)
            found = [self._repository.entered_order(n) for n in numbers]
        except Exception as exc:
            log.warning("Galaxus cancellation %s: A3 not read: %s", order_id, exc)
            return None
        return [(o.order_number, o.status) for o in found if o is not None]

    # --- internals ---------------------------------------------------------------------------

    def _read(self, record: CancelRecord) -> bytes | None:
        try:
            return (self._folder / record.archive_name).read_bytes()
        except OSError:
            return None

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            log.error("Galaxus cancellation list %s unreadable: %s", self._path, exc)
            self._on_event(f"Galaxus: Stornierungsliste {self._path} unlesbar – bitte prüfen.")
            return
        cutoff = (self._clock() - timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds")
        for item in data if isinstance(data, list) else []:
            try:
                record = CancelRecord(**item)
            except TypeError:
                continue
            if record.received_at >= cutoff:
                self._records.append(record)

    def _save(self) -> None:
        """Caller holds the lock."""
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(r) for r in self._records], indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._path)


# --- email ------------------------------------------------------------------------------------

def _quantity(value: Decimal) -> str:
    return f"{value.normalize():f}"


def _what_to_do(documents: list[tuple[str, str]] | None, robot: str) -> list[str]:
    portal = "Danach die Stornierung im Partner-Portal beantworten."
    if documents is None:
        return ["A3 war nicht erreichbar: bitte selbst nachsehen, wie weit die Bestellung ist.", portal]
    if any(status in ("l", "f") for _, status in documents):
        return ["Mindestens ein Teil ist schon geliefert oder verrechnet. Bitte mit der Logistik klären, was noch "
                "gestoppt werden kann.", portal]
    if documents:
        return ["Bitte sofort die Logistik informieren, damit nichts verschickt wird, und den Auftrag in A3 anpassen "
                "oder löschen.", portal]
    if robot == "removed":
        return ["Die Bestellung war noch nicht in A3 und wird jetzt nicht mehr automatisch erfasst.", portal]
    if robot == "running":
        return ["Der A3-Roboter erfasst die Bestellung gerade. Bitte den Auftrag danach in A3 löschen.", portal]
    return ["In A3 gibt es keinen Auftrag mit dieser Referenz. Bitte prüfen, ob er noch erfasst wird oder die "
            "Referenz fehlt.", portal]


def render(request: CancelRequest, order, documents: list[tuple[str, str]] | None,
           robot: str = "") -> tuple[str, str, str]:
    """(subject, plain text, HTML). `order` is the order as received (GalaxusOrder) or None."""
    ordered = {i.line_id: i for i in order.items} if order is not None else {}
    scope = ("ganze Bestellung" if cancels_everything(request, order)
             else "Teil der Bestellung" if order is not None else "siehe Positionen")
    subject = f"STORNIERUNG Galaxus-Bestellung {request.order_id} – bitte sofort prüfen"
    headline = "Galaxus möchte eine Bestellung stornieren"
    facts = [("Galaxus-Bestellung", request.order_id), ("Umfang", scope)]
    if documents is None:
        facts.append(("In A3", "konnte nicht gelesen werden"))
    elif not documents:
        facts.append(("In A3", "kein Auftrag mit dieser Referenz"))
    else:
        facts += [("A3-Auftrag", f"{number}: {_STATUS.get(status, f'Status {status}')}") for number, status in documents]
    rows = []
    for item in request.items:
        known = ordered.get(item.line_id)
        rows.append((item.article or (known.supplier_pid if known else "") or "?",
                     known.description if known else "", _quantity(item.quantity),
                     _quantity(known.quantity) if known else "–"))
    return subject, *_layout(headline, _what_to_do(documents, robot), facts, rows)


def render_unreadable(record: CancelRecord) -> tuple[str, str, str]:
    return ("STORNIERUNG von Galaxus nicht lesbar – bitte sofort prüfen",
            *_layout("Galaxus hat eine Stornierung geschickt, die G-Track nicht lesen kann",
                     ["Bitte im Partner-Portal nachsehen, welche Bestellung storniert werden soll."],
                     [("Datei", record.file_name), ("Grund", record.error or "Datei fehlt")], []))


def _layout(headline: str, message: list[str], facts: list[tuple[str, str]],
            rows: list[tuple[str, str, str, str]]) -> tuple[str, str]:
    footer = "Die Datei von Galaxus ist angehängt. Automatisch erstellt von G-Track."
    width = max(len(k) for k, _ in facts) + 1
    text = [headline.upper(), "", *message, "", *(f"{k + ':':<{width}} {v}" for k, v in facts)]
    if rows:
        text += ["", "Zu stornieren:", *(f"  {cancel} von {total} × {article}  {name}".rstrip()
                                         for article, name, cancel, total in rows)]
    text += ["", footer]

    # Tables and inline styles only (Outlook).
    cell = "padding:6px 10px;border-bottom:1px solid #e0e0e0;vertical-align:top;"
    head = "padding:6px 10px;background:#f5f5f5;border-bottom:2px solid #d0d0d0;text-align:left;font-weight:600;"
    right = "text-align:right;white-space:nowrap;"
    html = ['<div style="font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#222;max-width:760px;">',
            '<div style="background:#fdecea;border-left:5px solid #d32f2f;padding:12px 16px;margin-bottom:18px;">',
            f'<div style="font-size:18px;font-weight:600;margin-bottom:6px;">{escape(headline)}</div>',
            *(f'<div style="margin:4px 0;">{escape(m)}</div>' for m in message), "</div>",
            '<table style="border-collapse:collapse;margin-bottom:18px;">',
            *(f'<tr><td style="padding:3px 16px 3px 0;color:#666;white-space:nowrap;">{escape(k)}</td>'
              f'<td style="padding:3px 0;">{escape(v)}</td></tr>' for k, v in facts), "</table>"]
    if rows:
        html += ['<table style="border-collapse:collapse;width:100%;">',
                 f'<tr><th style="{head}">Artikel</th><th style="{head}">Bezeichnung</th>'
                 f'<th style="{head}{right}">Stornieren</th><th style="{head}{right}">Bestellt</th></tr>',
                 *(f'<tr><td style="{cell}white-space:nowrap;">{escape(article)}</td><td style="{cell}">{escape(name)}</td>'
                   f'<td style="{cell}{right}font-weight:600;">{escape(cancel)}</td>'
                   f'<td style="{cell}{right}">{escape(total)}</td></tr>' for article, name, cancel, total in rows),
                 "</table>"]
    html.append('<div style="font-size:12px;color:#888;margin-top:18px;border-top:1px solid #e0e0e0;padding-top:8px;">'
                f'{footer}</div></div>')
    return "\n".join(text), "\n".join(html)
