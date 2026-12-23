"""Cancellation requests from Galaxus (CANP) and our answer to them (CANR, OpenTrans 2.1).

Nobody watches the Partner Portal, so this email is the only notice. OrderInbox hands over every
GCANP_<SupplierId>_<OrderId>_<Timestamp>.xml. Each one is kept in galaxus/canp/, remembered in
galaxus_cancellations.json and then mailed to cancel_notify_email. A failed email is repeated until it
goes out, also across restarts. A file that can't be read is mailed too, with the file attached.

The email says what Galaxus wants to cancel and how far the order is in A3. An order that is
cancelled completely and still waits for the A3 robot is taken out of its queue. Nothing else is
changed in A3.

Whoever gets CANP must answer with CANR. A person decides: the email's two buttons open a page on
this server (GET /storno, company network), and only its confirm button (POST) calls answer(). Just
opening the link changes nothing, because mail scanners open links too. The link carries a random
token per request. Every article is accepted or rejected on its own, but only with its whole quantity;
the first answer counts. If the order was still waiting for the robot and some articles are kept, the
robot enters those. The upload is repeated until it works, and everybody who got the alert gets the
result by email.

Galaxus only sends these files if "CANP" is switched on for us.
"""

from __future__ import annotations

import json
import logging
import secrets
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
from .delr import gtin14

log = logging.getLogger(__name__)

CANP_PREFIX = "GCANP_"
MAIL_RETRY = timedelta(minutes=5)
UPLOAD_RETRY = timedelta(minutes=10)
# After this many failed uploads (about an hour) the recipients are told by email, once.
UPLOAD_WARN_AFTER = 6
MAX_COMMENT = 100  # dtSTRING[100] in Galaxus's CANR documentation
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
    gtin: str = ""
    buyer_pid: str = ""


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
                                _text(item, _O + "PRODUCT_ID", _B + "SUPPLIER_PID"), quantity,
                                _text(item, _O + "PRODUCT_ID", _B + "INTERNATIONAL_PID"),
                                _text(item, _O + "PRODUCT_ID", _B + "BUYER_PID")))
    if not items:
        raise CancelParseError("keine Positionen")
    return CancelRequest(order_id, _text(info, _O + "CANCELREQUEST_DATE"), tuple(items))


def match_lines(request: CancelRequest, order) -> list:
    """The order line (or None) behind each line of the request. Galaxus numbers the lines of a request
    on its own (seen 2026-12-23: line 1 of the request was line 2 of the order), so the article decides;
    the line number only picks between several lines with the same article, or stands in if the request
    names no article at all."""
    found = []
    for item in request.items:
        lines = list(order.items) if order is not None else []
        gtin = gtin14(item.gtin)
        if item.article or gtin or item.buyer_pid:
            lines = ([i for i in lines if item.article and i.supplier_pid.upper() == item.article.upper()]
                     or [i for i in lines if gtin and gtin14(i.gtin) == gtin]
                     or [i for i in lines if item.buyer_pid and i.buyer_pid == item.buyer_pid])
            found.append(next((i for i in lines if i.line_id == item.line_id), lines[0] if lines else None))
        else:
            found.append(next((i for i in lines if i.line_id == item.line_id), None))
    return found


def cancels_everything(request: CancelRequest, order) -> bool:
    """Whether the request covers the full quantity of every line of the order (GalaxusOrder)."""
    if order is None or not order.items:
        return False
    cancelled: Counter = Counter()
    for item, known in zip(request.items, match_lines(request, order)):
        if known is not None:
            cancelled[known.line_id] += item.quantity
    return all(cancelled[i.line_id] >= i.quantity for i in order.items)


def build_canr(request: CancelRequest, order, reasons: list[str], now: datetime) -> bytes:
    """The CANCELCONFIRMATION with one answer per line of the request: "" accepts it, a text rejects it for
    that reason. ValueError if Galaxus's mandatory article
    number or GTIN is neither in the request nor in the order."""
    ET.register_namespace("", edi.OPENTRANS_NS)
    ET.register_namespace("bmecat", edi.BMECAT_NS)
    root = ET.Element(_O + "CANCELCONFIRMATION", {"version": "2.1"})
    info = ET.SubElement(ET.SubElement(root, _O + "CANCELCONFIRMATION_HEADER"), _O + "CANCELCONFIRMATION_INFO")
    ET.SubElement(info, _O + "ORDER_ID").text = request.order_id
    ET.SubElement(info, _O + "CANCELCONFIRMATION_DATE").text = now.strftime("%Y-%m-%dT%H:%M:%S")
    lines = ET.SubElement(root, _O + "CANCELCONFIRMATION_ITEM_LIST")
    for item, known, reason in zip(request.items, match_lines(request, order), reasons, strict=True):
        article = item.article or (known.supplier_pid if known else "")
        gtin = gtin14(item.gtin) or gtin14(known.gtin if known else "")
        buyer_pid = item.buyer_pid or (known.buyer_pid if known else "")
        if not article or not gtin:
            raise ValueError(f"Position {item.line_id or '?'} ohne {'EAN' if article else 'Artikelnummer'}")
        line = ET.SubElement(lines, _O + "CANCELCONFIRMATION_ITEM")
        product = ET.SubElement(line, _O + "PRODUCT_ID")
        ET.SubElement(product, _B + "SUPPLIER_PID").text = article
        ET.SubElement(product, _B + "INTERNATIONAL_PID").text = gtin
        if buyer_pid:
            ET.SubElement(product, _B + "BUYER_PID").text = buyer_pid
        ET.SubElement(line, _O + "QUANTITY").text = _quantity(item.quantity)
        ET.SubElement(line, _O + "REQUESTACCEPTED").text = "false" if reason else "true"
        if reason:
            ET.SubElement(line, _O + "RESPONSECOMMENT").text = reason
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


class A3Orders(Protocol):
    def entry_orders_with_reference(self, reference: str, customer_id: str) -> list[str]: ...

    def entered_order(self, order_number: str): ...


class RobotQueue(Protocol):
    def cancel(self, order_id: str) -> str: ...

    def restore(self, order_id: str, dropped: list[str]) -> bool: ...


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
    # Our answer
    token: str = ""  # in the email's links
    answer: str = ""  # "accepted" / "rejected" / "mixed"
    reasons: list[str] = field(default_factory=list)  # per line of the request: "" = accepted, else why not
    comment: str = ""  # up to 1.5.1: the one reason for all lines
    answered_at: str = ""
    restored: bool = False  # rejected, and back in the A3 robot's queue
    canr_file: str = ""
    canr_status: str = ""  # "pending" → "sent" ("written" in local mode)
    canr_attempts: int = 0
    canr_due: str = ""
    canr_error: str = ""
    warned_at: str = ""  # email about the upload that keeps failing
    result_mailed_at: str = ""
    result_due: str = ""


@dataclass(frozen=True)
class CancelView:
    """One request for the answer page."""

    record: CancelRecord
    request: CancelRequest
    rows: list[tuple[str, str, str, str]]
    whole: bool
    documents: list[tuple[str, str]] | None

    @property
    def reasons(self) -> list[str]:
        return _reasons(self.record, len(self.rows))

    @property
    def shipped(self) -> bool:
        return any(status in ("l", "f") for _, status in self.documents or [])


class CancelAlerts:
    """add() and tick() are both called by OrderInbox, on its thread; view() and answer() by the web page."""

    def __init__(self, config: Config, repository: A3Orders, path: Path, folder: Path,
                 find_order: Callable[[str], object], sender: Sender | None = None,
                 entry: RobotQueue | None = None, uploader: edi.Uploader | None = None,
                 link_base: Callable[[], str] = lambda: "", on_event: Callable[[str], None] = lambda text: None,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        self.config = config
        self._repository = repository
        self._path = path
        self._folder = folder
        self._find_order = find_order
        self._sender = sender
        self._entry = entry
        self._uploader = uploader
        self._link_base = link_base  # "http://server:port", asked per email
        self._on_event = on_event
        self._clock = clock
        self._lock = threading.Lock()
        self._upload_lock = threading.Lock()  # the page and tick() must not upload the same answer twice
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
        record = CancelRecord(name, archive_name, stamp, mail_due=stamp, token=secrets.token_urlsafe(24))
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
            uploads = [r for r in self._records if r.canr_status == "pending" and r.canr_due <= stamp]
        addresses = self.config.cancel_notify_email.strip() or self.config.ordp_notify_email
        recipients = [a.strip() for a in addresses.replace(";", ",").split(",") if a.strip()]
        can_mail = bool(recipients) and self._sender is not None
        if can_mail:
            for record in due:
                self._mail(record, recipients)
        for record in uploads:
            self._upload(record)
        if can_mail:
            self._mail_results(recipients, stamp)

    # --- answering ---------------------------------------------------------------------------

    def view(self, token: str) -> CancelView | None:
        """The request behind a link from the email; None if there is none (any more)."""
        record = self._by_token(token)
        data = self._read(record) if record is not None and record.order_id else None
        if record is None or data is None:
            return None
        request = parse_cancel(data)
        order = self._find_order(request.order_id)
        return CancelView(record, request, _rows(request, order), cancels_everything(request, order),
                          self._a3_state(request.order_id))

    def answer(self, token: str, decisions: list[str | None]) -> str:
        """Records the decision per line (None = accepted, else the reason for rejecting it) and sends
        it at once. "" if it counts, else why not. An upload that fails is repeated by tick()."""
        reasons = ["" if d is None else " ".join(d.split()) for d in decisions]
        if any(d is not None and not 0 < len(r) <= MAX_COMMENT for d, r in zip(decisions, reasons)):
            return f"Für abgelehnte Artikel braucht Galaxus einen Grund (höchstens {MAX_COMMENT} Zeichen)."
        record = self._by_token(token)
        data = self._read(record) if record is not None and record.order_id else None
        if record is None or data is None:
            return "Diese Stornierung gibt es nicht."
        request = parse_cancel(data)
        if len(reasons) != len(request.items):
            return "Bitte jeden Artikel annehmen oder ablehnen."
        # The CANR names articles, not lines: two different answers for one article can't be told apart.
        by_article: dict[str, set[bool]] = {}
        for row, reason in zip(_rows(request, self._find_order(request.order_id)), reasons):
            by_article.setdefault(row[0], set()).add(bool(reason))
        double = [article for article, answers in by_article.items() if len(answers) > 1]
        if double:
            return f"{', '.join(double)} steht mehrfach in der Stornierung: bitte überall gleich antworten."
        problem, _ = self._canr(record, data, reasons, self._clock())
        if problem:
            return f"{problem}. Bitte im Partner-Portal beantworten."
        stamp = self._clock().isoformat(timespec="seconds")
        with self._lock:
            if record.answer:
                return "Diese Stornierung wurde schon beantwortet."
            before = asdict(record)
            record.answer = "accepted" if not any(reasons) else "rejected" if all(reasons) else "mixed"
            record.reasons = reasons
            record.answered_at = record.canr_due = record.result_due = stamp
            record.canr_status = "pending"
            try:
                self._save()
            except OSError as exc:
                for key, value in before.items():
                    setattr(record, key, value)
                log.error("Galaxus cancellation %s: answer could not be saved: %s", record.order_id, exc)
                return "Die Antwort konnte nicht gespeichert werden. Bitte nochmals versuchen."
        log.info("Galaxus cancellation for order %s %s %s", record.order_id, record.answer, reasons)
        lines = match_lines(request, self._find_order(request.order_id))
        dropped = [line.line_id for line, reason in zip(lines, reasons) if line is not None and not reason]
        if any(reasons) and self._entry is not None and self._entry.restore(record.order_id, dropped):
            with self._lock:
                record.restored = True
                self._save()
        self._upload(record)
        return ""

    def _by_token(self, token: str) -> CancelRecord | None:
        with self._lock:
            return next((r for r in self._records if r.token and token
                         and secrets.compare_digest(r.token.encode(), token.encode())), None)

    def _canr(self, record: CancelRecord, data: bytes, reasons: list[str] | None,
              now: datetime) -> tuple[str, bytes]:
        """("", document) or (problem, b""). `reasons` None = the recorded answer."""
        if not self.config.galaxus_supplier_id.strip():
            return "Galaxus-Lieferantennummer fehlt in der Konfiguration", b""
        if not edi.safe_name(record.order_id):
            return "Bestellnummer enthält unzulässige Zeichen", b""
        request = parse_cancel(data)
        if reasons is None:
            reasons = _reasons(record, len(request.items))
        try:
            document = build_canr(request, self._find_order(request.order_id), reasons, now)
        except ValueError as exc:
            return str(exc), b""
        errors = edi.check(self.config, document)
        if errors:
            log.warning("CANR for order %s invalid:\n  %s", record.order_id, "\n  ".join(errors))
            return "Die Antwort passt nicht zum Galaxus-Schema", b""
        return "", document

    def _upload(self, record: CancelRecord) -> None:
        with self._upload_lock:
            if record.canr_status != "pending":
                return
            now = self._clock()
            target = edi.target(self.config)
            try:
                data = self._read(record)
                if data is None:
                    raise OSError(f"{record.archive_name} fehlt")
                problem, document = self._canr(record, data, None, now)
                if problem:
                    raise ValueError(problem)
                name = canr_file_name(self.config.galaxus_supplier_id.strip(), record.order_id, now)
                edi.archive(self._folder.with_name("canr"), name, document)
                if target != "local":
                    if self._uploader is None:
                        raise OSError("keine Verbindung eingerichtet")
                    self._uploader.upload(edi.out_dir(self.config), name, document)
            except Exception as exc:
                with self._lock:
                    record.canr_attempts += 1
                    record.canr_due = (now + UPLOAD_RETRY).isoformat(timespec="seconds")
                    record.canr_error = str(exc)[:200]
                    self._save()
                log.warning("CANR for order %s failed (%d): %s", record.order_id, record.canr_attempts, exc)
                if record.canr_attempts == 1:
                    self._on_event(f"Galaxus: Antwort zur Stornierung {record.order_id} nicht gesendet "
                                   f"(wird wiederholt) – {exc}")
                return
            with self._lock:
                record.canr_status = "written" if target == "local" else "sent"
                record.canr_file, record.canr_error = name, ""
                self._save()
        log.info("CANR %s for order %s %s", name, record.order_id, target)
        self._on_event(f"Galaxus: Stornierung {record.order_id} {ANSWER_TEXT[record.answer]}.")

    def _mail_results(self, recipients: list[str], stamp: str) -> None:
        with self._lock:
            due = [r for r in self._records if r.answer and not r.result_mailed_at and r.result_due <= stamp
                   and (r.canr_status != "pending" or (r.canr_attempts >= UPLOAD_WARN_AFTER and not r.warned_at))]
        for record in due:
            sent = record.canr_status != "pending"
            message = EmailMessage()
            data = self._read(record)
            request = parse_cancel(data) if data is not None else None
            order = self._find_order(request.order_id) if request is not None else None
            rows = _rows(request, order) if request is not None else []
            whole = request is not None and cancels_everything(request, order)
            message["Subject"], text = render_result(record, rows, self._a3_state(record.order_id), whole)
            message["From"], message["To"] = self.config.mail_from, ", ".join(recipients)
            message.set_content(text)
            try:
                self._sender.send(message)
            except Exception as exc:
                log.warning("Galaxus cancellation %s: result mail failed: %s", record.order_id, exc)
                with self._lock:
                    record.result_due = (self._clock() + MAIL_RETRY).isoformat(timespec="seconds")
                    self._save()
                continue
            with self._lock:
                if sent:
                    record.result_mailed_at = stamp
                else:
                    record.warned_at = stamp
                self._save()

    # --- alert -------------------------------------------------------------------------------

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
            base = self._link_base()
            problem, _ = self._canr(record, data, [""] * len(request.items), self._clock())
            if problem:
                log.warning("Galaxus cancellation %s can't be answered from here: %s", record.order_id, problem)
            link = f"{base}/storno?t={record.token}" if base and record.token and not problem else ""
            subject, text, html = render(request, self._find_order(request.order_id), self._a3_state(request.order_id),
                                         record.robot, link)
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


ANSWER_TEXT = {"accepted": "angenommen", "rejected": "abgelehnt", "mixed": "teilweise angenommen"}


def _reasons(record: CancelRecord, count: int) -> list[str]:
    """The recorded answer per line, also for records from before answers per article."""
    return record.reasons or [record.comment if record.answer == "rejected" else ""] * count


def canr_file_name(supplier_id: str, order_id: str, now: datetime) -> str:
    """GCANR_<SupplierId>_<OrderId>_<ours>_<Timestamp>.xml."""
    return f"GCANR_{supplier_id}_{order_id}_GT{order_id}_{now:%Y%m%d%H%M%S}.xml"


def _changes(rows: list[tuple[str, str, str, str]], reasons: list[str]) -> str:
    """What the accepted lines mean for the A3 order: "K6365 von 4 auf 2 Stück ändern, K4132 löschen"."""
    changes = []
    for (article, _, cancel, total), reason in zip(rows, reasons):
        if reason:
            continue
        try:
            left = Decimal(total) - Decimal(cancel)
        except InvalidOperation:  # "–": not in the order as received
            changes.append(f"{article} um {cancel} Stück verringern")
            continue
        changes.append(f"{article} von {total} auf {_quantity(left)} Stück ändern" if left > 0 else f"{article} löschen")
    return ", ".join(changes)


def next_steps(record: CancelRecord, documents: list[tuple[str, str]] | None,
               rows: list[tuple[str, str, str, str]], whole: bool) -> str:
    """What is left to do by hand after the answer. `whole`: the request covers the whole order."""
    numbers = ", ".join(number for number, _ in documents or [])
    if record.answer in ("accepted", "mixed"):
        part = record.answer == "mixed" or not whole
        changes = _changes(rows, _reasons(record, len(rows))) or "die stornierten Stückzahlen abziehen"
        if documents is None:
            return ("A3 war nicht erreichbar: bitte prüfen, ob es einen Auftrag gibt, und ihn "
                    + (f"anpassen: {changes}." if part else "löschen."))
        if any(status in ("l", "f") for _, status in documents):
            return f"Achtung: A3-Auftrag {numbers} ist schon geliefert oder verrechnet. Bitte sofort mit der " \
                   "Logistik klären."
        if documents and part:
            return (f"Jetzt die Logistik informieren und den A3-Auftrag {numbers} anpassen: {changes}. "
                    "Alles andere bleibt drin und wird geliefert.")
        if documents:
            return f"Jetzt die Logistik informieren und den A3-Auftrag {numbers} löschen."
        if record.restored:
            return "Die übrigen Artikel werden jetzt automatisch in A3 erfasst, ohne die stornierten."
        if record.robot == "running" and part:
            return f"Der A3-Roboter hat die Bestellung gerade erfasst. Bitte in A3 anpassen: {changes}."
        if record.robot == "running":
            return "Der A3-Roboter hat die Bestellung gerade erfasst. Bitte den Auftrag in A3 löschen."
        if record.robot == "removed":
            return "Die Bestellung wird nicht in A3 erfasst. Es ist nichts mehr zu tun."
        return ("In A3 gibt es noch keinen Auftrag mit dieser Referenz. Falls er noch erfasst wird, ihn dort "
                + (f"anpassen: {changes}." if part else "löschen."))
    if documents:
        return f"Die Bestellung gilt weiter: A3-Auftrag {numbers} bleibt bestehen."
    if record.restored:
        return "Die Bestellung gilt weiter und wird jetzt wieder automatisch in A3 erfasst."
    return "Die Bestellung gilt weiter. Bitte prüfen, ob sie in A3 erfasst ist."


def render_result(record: CancelRecord, rows: list[tuple[str, str, str, str]],
                  documents: list[tuple[str, str]] | None, whole: bool) -> tuple[str, str]:
    """(subject, text) once the answer is out, or if it can't be sent."""
    answer = ANSWER_TEXT[record.answer]
    lines = [""] if rows else []
    for (article, name, quantity, _), reason in zip(rows, _reasons(record, len(rows))):
        lines.append(f"  {'ABGELEHNT ' if reason else 'angenommen'}  {quantity} × {article}  {name}".rstrip()
                     + (f"  (Grund: {reason})" if reason else ""))
    if record.canr_status == "pending":
        return (f"Antwort zur Stornierung {record.order_id} NICHT gesendet",
                "\n".join([f"Die Stornierung der Galaxus-Bestellung {record.order_id} wurde {answer}, aber die Antwort "
                           "konnte noch nicht an Galaxus gesendet werden.", *lines, "",
                           f"Fehler: {record.canr_error}", "",
                           "G-Track versucht es alle 10 Minuten weiter. Wenn es eilt, bitte im Partner-Portal "
                           "nachsehen."]))
    note = {"written": ["", "Lokaler Modus: Die Antwort wurde nur als Datei gespeichert, nicht gesendet."]}
    return (f"Stornierung {record.order_id} {answer}",
            "\n".join([f"Die Stornierung der Galaxus-Bestellung {record.order_id} wurde {answer}.", *lines, "",
                       next_steps(record, documents, rows, whole), *note.get(record.canr_status, []), "",
                       "Automatisch erstellt von G-Track."]))


def _rows(request: CancelRequest, order) -> list[tuple[str, str, str, str]]:
    """(article, name, quantity to cancel, quantity ordered) per line."""
    rows = []
    for item, known in zip(request.items, match_lines(request, order)):
        rows.append((item.article or (known.supplier_pid if known else "") or "?",
                     known.description if known else "", _quantity(item.quantity),
                     _quantity(known.quantity) if known else "–"))
    return rows


def _what_to_do(documents: list[tuple[str, str]] | None, robot: str, link: str) -> list[str]:
    portal = ("Danach Galaxus antworten: mit den Knöpfen unten annehmen oder ablehnen (nur im Firmennetz)." if link
              else "Danach die Stornierung im Partner-Portal beantworten.")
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
           robot: str = "", link: str = "") -> tuple[str, str, str]:
    """(subject, plain text, HTML). `order` is the order as received (GalaxusOrder) or None; `link` is
    the answer page."""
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
    return subject, *_layout(headline, _what_to_do(documents, robot, link), facts, _rows(request, order), link)


def render_unreadable(record: CancelRecord) -> tuple[str, str, str]:
    return ("STORNIERUNG von Galaxus nicht lesbar – bitte sofort prüfen",
            *_layout("Galaxus hat eine Stornierung geschickt, die G-Track nicht lesen kann",
                     ["Bitte im Partner-Portal nachsehen, welche Bestellung storniert werden soll."],
                     [("Datei", record.file_name), ("Grund", record.error or "Datei fehlt")], []))


def _layout(headline: str, message: list[str], facts: list[tuple[str, str]],
            rows: list[tuple[str, str, str, str]], link: str = "") -> tuple[str, str]:
    footer = "Die Datei von Galaxus ist angehängt. Automatisch erstellt von G-Track."
    width = max(len(k) for k, _ in facts) + 1
    text = [headline.upper(), "", *message, "", *(f"{k + ':':<{width}} {v}" for k, v in facts)]
    if rows:
        text += ["", "Zu stornieren:", *(f"  {cancel} von {total} × {article}  {name}".rstrip()
                                         for article, name, cancel, total in rows)]
    if link:
        text += ["", f"Annehmen: {link}&a=ja", f"Ablehnen: {link}&a=nein"]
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
    if link:
        html += ['<table style="border-collapse:separate;margin-top:20px;"><tr>',
                 *(f'<td bgcolor="{colour}" style="border-radius:4px;"><a href="{escape(link)}&amp;a={answer}" '
                   'style="display:inline-block;padding:10px 20px;color:#ffffff;font-weight:600;'
                   f'text-decoration:none;">{label}</a></td><td style="width:12px;"></td>'
                   for colour, answer, label in (("#2e7d32", "ja", "Stornierung annehmen"),
                                                 ("#c62828", "nein", "Stornierung ablehnen"))),
                 "</tr></table>",
                 '<div style="font-size:12px;color:#888;margin-top:6px;">Der Knopf öffnet eine Seite, auf der die '
                 'Antwort pro Artikel angepasst und bestätigt wird. Erst dann geht sie an Galaxus.</div>']
    html.append('<div style="font-size:12px;color:#888;margin-top:18px;border-top:1px solid #e0e0e0;padding-top:8px;">'
                f'{footer}</div></div>')
    return "\n".join(text), "\n".join(html)
