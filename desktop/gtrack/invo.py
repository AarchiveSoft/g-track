"""Galaxus invoices (INVO, OpenTrans 2.1) from the A3 invoices of Galaxus orders.

Staff invoice Galaxus orders in A3 as before. Every invo_poll_minutes the queue looks for A3 invoices
of the Galaxus customer addresses dated from invo_start_date on, and sends each one
invo_delay_minutes after it first appears (a correction in A3 until then is picked up: everything is
read again when sending).

One INVO per A3 invoice (A3 invoices one order at a time):
- INVOICE_ID = A3 invoice number, DELIVERYNOTE_ID = A3 order number (= delivery note and DELR ID),
  ORDER_ID = the Galaxus order number from the Referenz field.
- Prices per line are net (after the line discount), with the VAT rate of the line's VAT code at the
  invoice date; QR reference and QR-IBAN go along as payment references.
Held for the Partner Portal / paper (reported in the window): service orders without a numeric Galaxus
order number, credit notes, articles without EAN, shipping-cost lines, totals that don't add up, and
missing issuer data (our own A3 address galaxus_issuer_address_number, the VAT number). A held invoice is checked again at every poll for a week, so a fix in A3 still
sends it.
"""

from __future__ import annotations

import json
import logging
import threading
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Callable, Protocol

from . import edi
from .config import Config
from .delr import DelrAddress, galaxus_order_id, gtin14
from .ordp import GalaxusOrder

log = logging.getLogger(__name__)

TICK_S = 30
RETRY_AFTER = timedelta(minutes=10)
MAX_ATTEMPTS = 36
# Held invoices are checked again this long (staff may fix the article or the order in A3).
RECHECK_DAYS = 7
INVO_KEEP_DAYS = 400
# Swiss totals are rounded to 5 Rappen.
TOTAL_TOLERANCE = Decimal("0.05")

BUYER = DelrAddress(name="Digitec Galaxus AG", name2="Accounting", street="Pfingstweidstrasse 60b",
                    zip_code="8005", city="Zürich", country_code="CH")

HELD_TEXT = {
    "no_order_id": "keine Galaxus-Bestellnummer im Feld Referenz",
    "credit_note": "Gutschrift (nicht automatisch)",
    "no_items": "keine Artikel in der Rechnung",
    "missing_gtin": "Artikel ohne EAN",
    "shipping_costs": "Versandkosten in der Rechnung",
    "missing_vat_rate": "MWST-Satz einer Position unbekannt",
    "totals_mismatch": "Positionen ergeben nicht den Rechnungsbetrag",
    "no_supplier_id": "Galaxus-Lieferantennummer fehlt in der Konfiguration",
    "no_issuer": "eigene Adresse (A3) oder MWST-Nummer (Konfiguration) fehlt",
    "invalid": "XML ungültig (Schema)",
    "unknown_invoice": "Rechnung nicht mehr in A3",
}
# Reasons that a change in A3 can fix: such invoices are checked again.
RECHECK = {"no_order_id", "no_items", "missing_gtin", "shipping_costs", "missing_vat_rate", "totals_mismatch",
           "no_supplier_id", "no_issuer", "unknown_invoice"}


@dataclass(frozen=True)
class InvoItem:
    supplier_pid: str
    ean: str
    description: str
    quantity: Decimal
    price: Decimal  # list price per unit, before the line discount
    discount: Decimal  # line discount in percent
    line_amount: Decimal  # net, after discount
    vat_rate: Decimal | None  # percent, e.g. 8.1
    vat_amount: Decimal
    shipping: bool = False

    @property
    def net_price(self) -> Decimal:
        return (self.price * (100 - self.discount) / 100).quantize(Decimal("0.0001"), ROUND_HALF_UP).normalize()


@dataclass(frozen=True)
class InvoInfo:
    invoice_number: str
    invoice_date: datetime
    order_number: str  # = delivery note number
    customer_id: str
    reference: str  # o1_referenz: the Galaxus order ID
    delivery_from: datetime | None
    delivery_to: datetime | None
    total: Decimal  # incl. VAT
    vat_total: Decimal
    currency: str
    qr_reference: str
    address: DelrAddress
    items: tuple[InvoItem, ...] = ()
    issuer: DelrAddress | None = None  # us, from A3 (galaxus_issuer_address_number)


class InvoRepository(Protocol):
    def galaxus_invoices(self, since: date, customer_ids: list[str]) -> list[tuple[str, str]]:
        """(order number, invoice number) of the invoices of these customers dated since then."""

    def invo_info(self, order_number: str) -> InvoInfo | None: ...

    def address(self, address_number: str) -> DelrAddress | None:
        """An A3 address by its number (adresse.a1_adressnummer)."""


# --- rules ------------------------------------------------------------------------------------

def held_reason(info: InvoInfo, config: Config) -> str:
    """Why this invoice can't go out automatically ("" = it can)."""
    if not galaxus_order_id(info.reference):
        return "no_order_id"
    if info.total < 0:
        return "credit_note"
    if not info.items:
        return "no_items"
    if any(item.shipping for item in info.items):
        return "shipping_costs"
    if any(not gtin14(item.ean) for item in info.items):
        return "missing_gtin"
    if any(item.vat_rate is None for item in info.items):
        return "missing_vat_rate"
    net = sum((item.line_amount for item in info.items), Decimal(0))
    vat = sum((item.vat_amount for item in info.items), Decimal(0))
    # A3 computes the invoice VAT on the net total; the rounded line VATs may add up a little differently.
    vat_tolerance = Decimal("0.01") + Decimal("0.005") * len(info.items)
    if abs(net + info.vat_total - info.total) > TOTAL_TOLERANCE or abs(vat - info.vat_total) > vat_tolerance:
        return "totals_mismatch"
    if not config.galaxus_supplier_id.strip():
        return "no_supplier_id"
    issuer = info.issuer
    if not (config.galaxus_vat_id.strip() and issuer and issuer.name and issuer.street and issuer.zip_code
            and issuer.city):
        return "no_issuer"
    return ""


# --- document ---------------------------------------------------------------------------------

def _money(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.01'), ROUND_HALF_UP)}"


def _number(value: Decimal) -> str:
    text = f"{value.normalize():f}"
    return text


def _stamp(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%S")


def _country(code: str) -> str:
    return {"CH": "Schweiz", "LI": "Liechtenstein", "DE": "Deutschland", "AT": "Österreich"}.get(code, code)


def build_xml(info: InvoInfo, config: Config, generated_at: datetime, order: GalaxusOrder | None = None) -> bytes:
    """The INVOICE. `order` (the archived ORDP) adds Galaxus's line numbers and product numbers."""
    ET.register_namespace("", edi.OPENTRANS_NS)
    ET.register_namespace("bmecat", edi.BMECAT_NS)
    o = lambda tag: f"{{{edi.OPENTRANS_NS}}}{tag}"  # noqa: E731
    b = lambda tag: f"{{{edi.BMECAT_NS}}}{tag}"  # noqa: E731

    def sub(parent, tag, text=None, **attrs):
        element = ET.SubElement(parent, tag, attrs)
        if text is not None:
            element.text = text
        return element

    def address(parent, a: DelrAddress, vat_id: str = "") -> None:
        element = sub(parent, o("ADDRESS"))
        if a.name:
            sub(element, b("NAME"), a.name)
        if a.name2:
            sub(element, b("NAME2"), a.name2)
        if a.street:
            sub(element, b("STREET"), a.street)
        if a.zip_code:
            sub(element, b("ZIP"), a.zip_code)
        if a.city:
            sub(element, b("CITY"), a.city)
        if a.country_code:
            sub(element, b("COUNTRY"), _country(a.country_code))
            sub(element, b("COUNTRY_CODED"), a.country_code)
        if vat_id:
            sub(element, b("VAT_ID"), vat_id)

    order_id = galaxus_order_id(info.reference)
    root = ET.Element(o("INVOICE"), {"version": "2.1"})
    header = sub(root, o("INVOICE_HEADER"))
    sub(sub(header, o("CONTROL_INFO")), o("GENERATION_DATE"), _stamp(generated_at))
    head = sub(header, o("INVOICE_INFO"))
    sub(head, o("INVOICE_ID"), info.invoice_number)
    sub(head, o("INVOICE_DATE"), _stamp(info.invoice_date))
    sub(head, o("DELIVERYNOTE_ID"), info.order_number)
    delivered_from = info.delivery_from or info.invoice_date
    delivered_to = info.delivery_to or delivered_from
    dates = sub(head, o("DELIVERY_DATE"))
    sub(dates, o("DELIVERY_START_DATE"), _stamp(delivered_from))
    sub(dates, o("DELIVERY_END_DATE"), _stamp(delivered_to))
    parties = sub(head, o("PARTIES"))
    buyer = sub(parties, o("PARTY"))
    sub(buyer, o("PARTY_ROLE"), "buyer")
    address(buyer, BUYER)
    issuer = sub(parties, o("PARTY"))
    sub(issuer, b("PARTY_ID"), config.galaxus_supplier_id.strip(), type="supplier_specific")
    sub(issuer, o("PARTY_ROLE"), "invoice_issuer")
    address(issuer, info.issuer or DelrAddress("", "", "", "", "", ""), vat_id=config.galaxus_vat_id.strip())
    delivery = sub(parties, o("PARTY"))
    sub(delivery, o("PARTY_ROLE"), "delivery")
    address(delivery, info.address)  # Galaxus: the ADDRESS must be there even if empty
    reference = "".join(info.qr_reference.split())
    if reference:
        sub(head, o("REMARKS"), reference, type="qrr")
        iban = "".join(config.galaxus_qr_iban.split())
        if iban:
            sub(head, o("REMARKS"), iban, type="qriban")
    sub(head, b("CURRENCY"), info.currency or "CHF")
    history = sub(header, o("ORDER_HISTORY"))
    sub(history, o("ORDER_ID"), order_id)
    sub(history, o("SUPPLIER_ORDER_ID"), info.order_number)

    galaxus_lines = _galaxus_lines(order)
    items = sub(root, o("INVOICE_ITEM_LIST"))
    for number, item in enumerate(info.items, start=1):
        line = sub(items, o("INVOICE_ITEM"))
        sub(line, o("LINE_ITEM_ID"), str(number))
        product = sub(line, o("PRODUCT_ID"))
        sub(product, b("SUPPLIER_PID"), item.supplier_pid)
        sub(product, b("INTERNATIONAL_PID"), gtin14(item.ean), type="gtin")
        matched = galaxus_lines.get(gtin14(item.ean)) or galaxus_lines.get(item.supplier_pid.upper())
        if matched and matched.buyer_pid:
            sub(product, b("BUYER_PID"), matched.buyer_pid)
        description = item.description.splitlines()[0].strip()[:150] if item.description.strip() else ""
        if description:
            sub(product, b("DESCRIPTION_SHORT"), description)
        sub(line, o("QUANTITY"), _number(item.quantity))
        sub(line, b("ORDER_UNIT"), "C62")
        price = sub(line, o("PRODUCT_PRICE_FIX"))
        sub(price, b("PRICE_AMOUNT"), _number(item.net_price))
        tax = sub(price, o("TAX_DETAILS_FIX"))
        sub(tax, b("TAX"), _number(item.vat_rate / 100))
        sub(tax, o("TAX_AMOUNT"), _money(item.vat_amount))
        sub(line, o("PRICE_LINE_AMOUNT"), _money(item.line_amount))
        ref = sub(line, o("ORDER_REFERENCE"))
        sub(ref, o("ORDER_ID"), order_id)
        if matched and matched.line_id:
            sub(ref, o("LINE_ITEM_ID"), matched.line_id)

    net = sum((item.line_amount for item in info.items), Decimal(0))
    summary = sub(root, o("INVOICE_SUMMARY"))
    sub(summary, o("TOTAL_ITEM_NUM"), str(len(info.items)))
    sub(summary, o("NET_VALUE_GOODS"), _money(net))
    sub(summary, o("TOTAL_AMOUNT"), _money(info.total))
    total_tax = sub(summary, o("TOTAL_TAX"))
    rates = sorted({item.vat_rate for item in info.items})
    for rate in rates:
        detail = sub(total_tax, o("TAX_DETAILS_FIX"))
        sub(detail, b("TAX"), _number(rate / 100))
        # One rate (the usual case): the invoice's own VAT, as on the paper invoice.
        amount = info.vat_total if len(rates) == 1 else sum(
            (i.vat_amount for i in info.items if i.vat_rate == rate), Decimal(0))
        sub(detail, o("TAX_AMOUNT"), _money(amount))

    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _galaxus_lines(order: GalaxusOrder | None) -> dict:
    """Galaxus's order lines by GTIN-14 and by our article number (upper case)."""
    lines = {}
    for item in order.items if order else ():
        if gtin14(item.gtin):
            lines.setdefault(gtin14(item.gtin), item)
        if item.supplier_pid:
            lines.setdefault(item.supplier_pid.upper(), item)
    return lines


def file_name(supplier_id: str, info: InvoInfo, now: datetime) -> str:
    """GINVO_<SupplierId>_<OrderId>_<InvoiceNo>_<Timestamp>.xml (Galaxus file naming)."""
    return f"GINVO_{supplier_id}_{galaxus_order_id(info.reference)}_{info.invoice_number}_{now:%Y%m%d%H%M%S}.xml"


# --- queue ------------------------------------------------------------------------------------

@dataclass
class InvoRecord:
    """One A3 invoice. status: pending, sent, written (local only), held, failed."""

    invoice_number: str
    order_number: str
    seen_at: str
    send_at: str
    status: str = "pending"
    reason: str = ""
    attempts: int = 0
    file_name: str = ""
    sent_at: str = ""
    target: str = ""
    history: list[str] = field(default_factory=list)


class InvoQueue:
    """Thread-safe. `tick()` polls A3 when due and sends what is due; `start()` runs it in a thread."""

    def __init__(self, config: Config, repository: InvoRepository, uploader: edi.Uploader, path: Path,
                 folder: Path, find_order: Callable[[str], GalaxusOrder | None] = lambda order_id: None,
                 on_event: Callable[[str], None] = lambda text: None,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        self.config = config
        self._repository = repository
        self._uploader = uploader
        self._path = path
        self._folder = folder
        self._find_order = find_order
        self._on_event = on_event
        self._clock = clock
        self._lock = threading.Lock()
        self._records: dict[str, InvoRecord] = {}
        self._since = ""
        self._next_poll: datetime | None = None
        self._poll_failed = False
        # An unreadable queue file stops INVO: without the records, invoices could go out twice.
        self._broken = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._load()

    @property
    def enabled(self) -> bool:
        return self.config.invo_enabled

    def records(self) -> list[InvoRecord]:
        with self._lock:
            return sorted(self._records.values(), key=lambda r: r.seen_at, reverse=True)

    def since(self) -> date:
        """First invoice date that is sent: invo_start_date, else the day INVO was first switched on."""
        configured = self.config.invo_start_date.strip()
        if configured:
            return date.fromisoformat(configured)
        with self._lock:
            if not self._since:
                self._since = self._clock().date().isoformat()
                self._save()
            return date.fromisoformat(self._since)

    def tick(self) -> None:
        if not self.enabled or self._broken:
            return
        now = self._clock()
        if self._next_poll is None or now >= self._next_poll:
            self.poll(now)
        self._send_due(self._clock())

    def poll(self, now: datetime) -> list[str]:
        """Looks for new invoices in A3; returns the new invoice numbers."""
        self._next_poll = now + timedelta(minutes=max(1, self.config.invo_poll_minutes))
        try:
            found = self._repository.galaxus_invoices(self.since(), list(self.config.galaxus_customer_ids))
        except Exception as exc:
            log.warning("INVO: looking for invoices failed: %s", exc)
            if not self._poll_failed:
                self._on_event(f"Galaxus: Rechnungen konnten nicht gelesen werden – {exc}")
            self._poll_failed = True
            return []
        self._poll_failed = False
        stamp = now.isoformat(timespec="seconds")
        send_at = (now + timedelta(minutes=self.config.invo_delay_minutes)).isoformat(timespec="seconds")
        recheck_after = (now - timedelta(days=RECHECK_DAYS)).isoformat(timespec="seconds")
        new = []
        with self._lock:
            for order_number, invoice_number in found:
                record = self._records.get(invoice_number)
                if record is None:
                    self._records[invoice_number] = InvoRecord(invoice_number, order_number, seen_at=stamp,
                                                               send_at=send_at, history=[f"{stamp} found"])
                    new.append(invoice_number)
                elif record.status == "held" and record.reason in RECHECK and record.seen_at >= recheck_after:
                    record.status, record.send_at = "recheck", stamp
            if new:
                self._save()
        if new:
            log.info("INVO: new Galaxus invoices %s", ", ".join(new))
        return new

    def _send_due(self, now: datetime) -> None:
        stamp = now.isoformat(timespec="seconds")
        with self._lock:
            due = [r for r in self._records.values() if r.status in ("pending", "recheck") and r.send_at <= stamp]
        for record in due:
            self._send(record, now)

    def _send(self, record: InvoRecord, now: datetime) -> None:
        with self._lock:
            recheck = record.status == "recheck"
            if recheck:
                record.status = "held"  # stays so unless it can go out now
        try:
            info = self._repository.invo_info(record.order_number)
            if info is not None:
                info = replace(info, issuer=self._repository.address(self.config.galaxus_issuer_address_number))
        except Exception as exc:
            log.warning("INVO %s: database unreachable, trying again: %s", record.invoice_number, exc)
            with self._lock:
                record.send_at = (now + RETRY_AFTER).isoformat(timespec="seconds")
            return

        reason = ""
        if info is None or info.invoice_number != record.invoice_number:
            reason = "unknown_invoice"
        else:
            reason = held_reason(info, self.config)
        data, name = b"", ""
        if not reason:
            order = None
            try:
                order = self._find_order(galaxus_order_id(info.reference))
            except Exception as exc:  # only adds Galaxus's line numbers
                log.warning("INVO %s: Galaxus order not readable: %s", record.invoice_number, exc)
            data = build_xml(info, self.config, now, order)
            name = file_name(self.config.galaxus_supplier_id.strip(), info, now)
            errors = self._validate(data)
            if errors:
                log.warning("INVO %s invalid:\n  %s", name, "\n  ".join(errors))
                reason = "invalid"
            edi.archive(self._folder, name, data)
        if reason:
            with self._lock:
                self._set(record, "held", reason)
                self._save()
            if not recheck:
                log.warning("INVO %s (order %s) held: %s", record.invoice_number, record.order_number, reason)
                self._on_event(f"Galaxus: Rechnung {record.invoice_number} (Auftrag {record.order_number}) nicht "
                               f"automatisch gesendet – {HELD_TEXT.get(reason, reason)}. Bitte im Partner-Portal "
                               f"oder wie bisher einreichen.")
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
            record.file_name, record.sent_at, record.target = name, now.isoformat(timespec="seconds"), target
            self._save()
        what = "geschrieben (nur lokal)" if target == "local" else ("an Galaxus-Test gesendet" if target == "test"
                                                                      else "an Galaxus gesendet")
        log.info("INVO %s for invoice %s %s", name, record.invoice_number, target)
        self._on_event(f"Galaxus: Rechnung {record.invoice_number} (Auftrag {record.order_number}) {what}")

    def _upload_failed(self, record: InvoRecord, exc: Exception, now: datetime) -> None:
        with self._lock:
            record.attempts += 1
            if record.attempts >= MAX_ATTEMPTS:
                self._set(record, "failed", str(exc)[:200])
            else:
                record.status = "pending"
                record.send_at = (now + RETRY_AFTER).isoformat(timespec="seconds")
            self._save()
        log.warning("INVO upload for invoice %s failed (attempt %d): %s", record.invoice_number, record.attempts, exc)
        if record.status == "failed" or record.attempts == 1:
            final = ("endgültig – bitte im Partner-Portal oder wie bisher einreichen" if record.status == "failed"
                     else "wird wiederholt")
            self._on_event(f"Galaxus: Rechnung {record.invoice_number} nicht hochgeladen ({final}): {exc}")

    def _validate(self, data: bytes) -> list[str]:
        return edi.check(self.config, data)

    # --- internals ---------------------------------------------------------------------------

    def _set(self, record: InvoRecord, status: str, reason: str) -> None:
        """Caller holds the lock."""
        if status == record.status and reason == record.reason:
            return
        record.status, record.reason = status, reason
        record.history.append(f"{self._clock().isoformat(timespec='seconds')} {status} {reason}".rstrip())

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            # Not starting empty silently: the records stop an invoice from going out twice.
            log.error("INVO queue %s unreadable: %s", self._path, exc)
            self._on_event(f"Galaxus: Rechnungsliste {self._path} unlesbar – Rechnungen pausiert, bitte prüfen.")
            self._broken = True
            return
        self._since = str(data.get("since", "")) if isinstance(data, dict) else ""
        cutoff = (self._clock() - timedelta(days=INVO_KEEP_DAYS)).isoformat(timespec="seconds")
        for item in data.get("records", []) if isinstance(data, dict) else []:
            try:
                record = InvoRecord(**item)
            except TypeError:
                continue
            if record.status == "recheck":
                record.status = "held"
            if record.seen_at >= cutoff:
                self._records[record.invoice_number] = record

    def _save(self) -> None:
        """Caller holds the lock."""
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"since": self._since, "records": [asdict(r) for r in self._records.values()]},
                                  indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._path)

    def start(self) -> None:
        if self._thread:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="gtrack-invo", daemon=True)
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
                log.exception("INVO queue tick failed")
            if self._stop.wait(TICK_S):
                return


def describe(config: Config) -> str:
    if not config.invo_enabled:
        return "Galaxus-Rechnungen: aus"
    return {"local": "Galaxus-Rechnungen: nur lokal", "test": "Galaxus-Rechnungen: Test (PIT)",
            "live": "Galaxus-Rechnungen: live"}[edi.target(config)]
