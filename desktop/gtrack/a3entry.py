"""Galaxus orders entered in A3 by the A3 robot, checked against the database and reported by email.

A3 has no order import, so orders are typed into its screens like a person would. The robot
(robot/GTrackA3Robot.ps1) runs on VFS-01 in the session of the Windows user gtrack.a3, which signs
in automatically and stays signed in. It asks this queue for work over the HTTP API
(GET /robot/job, POST /robot/result with the robot token). The keystrokes are built here and follow
Alex's GambioToA3.ps1 (Galaxus part, used by Reto since 11/2026) step by step, plus Ctrl+S and
Ctrl+W at the end (an order left open in A3 stays locked for everyone else). Prices and the delivery
address are never typed: A3 takes them from the Galaxus customer (A3 price minus the discount stored
there; the warehouse address stored there). If Galaxus wants another address, the check reports it.

Flow of one order:
1. OrderInbox receives it and hands it over (add). The robot fetches it (take). Right before that,
   G-Track checks that every article exists in A3, that the order isn't in A3 yet, and which items
   are short in stock (those get delivery quantity 0, as in Alex's script).
2. The robot types and saves, then reports back. G-Track never trusts the report alone. It reads
   the new order from A3 and compares customer, reference, status, articles and quantities.
3. Reto (ordp_notify_email) gets one email per order with the original Galaxus file attached:
   - "erfasst": the A3 order number, prices Galaxus vs. A3, short stock;
   - "bitte prüfen": an A3 order exists but differs (the differences are listed);
   - "bitte von Hand erfassen": the robot couldn't do it. A CSV for "Webshop - A3" (Alex's
     script) is attached. Orders the robot left half-finished are named, so they can be deleted.
If the robot doesn't fetch an order within ROBOT_GRACE (switched off, signed out, A3 broken), the
order goes to Reto for manual entry, and it is never typed later.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path
from typing import Callable, Protocol

from .config import Config
from .ordp import GalaxusOrder, OrderParseError, Sender, parse_order, split_addresses

log = logging.getLogger(__name__)

TICK_S = 15
# The robot asks for work every ROBOT_POLL_S seconds.
ROBOT_POLL_S = 20
# Not fetched by then → manual entry. Long enough to ride out a restart of VFS-01.
ROBOT_GRACE = timedelta(minutes=20)
# The robot is considered gone if it hasn't asked for work for this long (reported once).
ROBOT_SILENT = timedelta(minutes=10)
# Typing + saving takes about a minute; a robot that hasn't reported by then has crashed.
TYPING_TIMEOUT = timedelta(minutes=10)
# After the robot's report the order is looked up this many times, CHECK_INTERVAL apart.
CHECK_TRIES = 4
CHECK_INTERVAL = timedelta(seconds=15)
# A failed attempt that left nothing in A3 is tried once more.
MAX_ATTEMPTS = 2
MAIL_RETRIES = 20
KEEP_DAYS = 400
PRICE_TOLERANCE = Decimal("0.02")

# status: waiting → typing → checking → done | check | manual (| skipped: already in A3)
FINAL = ("done", "check", "manual", "skipped")


# --- A3 data ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class EnteredLine:
    article: str
    quantity: Decimal
    backorder: Decimal = Decimal(0)
    price: Decimal | None = None  # A3 list price
    discount: Decimal | None = None  # percent

    @property
    def net_price(self) -> Decimal | None:
        if self.price is None:
            return None
        return (self.price * (100 - (self.discount or 0)) / 100).quantize(Decimal("0.01"))


@dataclass(frozen=True)
class EnteredOrder:
    order_number: str
    status: str
    customer_id: str  # do_stamm.d1o1_adress_id
    reference: str
    delivery_zip: str = ""
    delivery_city: str = ""
    lines: tuple[EnteredLine, ...] = ()
    delivery_street: str = ""


class EntryRepository(Protocol):
    def entry_stock(self, articles: list[str]) -> dict[str, Decimal]:
        """Stock in Ittigen of each article that exists in A3 and isn't blocked; others are missing."""

    def entry_orders_with_reference(self, reference: str, customer_id: str) -> list[str]: ...

    def entry_orders_saved_by(self, user: str, since: datetime) -> list[str]: ...

    def entered_order(self, order_number: str) -> EnteredOrder | None: ...


# --- keystrokes -------------------------------------------------------------------------------

def sendkeys_text(text: str) -> str:
    """Literal text for SendKeys: line breaks become spaces, + ^ % ~ ( ) { } [ ] are escaped."""
    return re.sub(r"([+^%~(){}\[\]])", r"{\1}", re.sub(r"[\r\n\t]+", " ", text))


def _quantity(value: Decimal) -> str:
    return str(int(value)) if value == value.to_integral_value() else f"{value.normalize():f}"


def _order_date(order: GalaxusOrder, today: datetime) -> str:
    """TTMMJJJJ, typed without dots (the field jumps on by itself, as in Alex's script)."""
    try:
        day = datetime.strptime(order.order_date[:10], "%Y-%m-%d")
    except ValueError:
        day = today
    return day.strftime("%d%m%Y")


def backorders(order: GalaxusOrder, stock: dict[str, Decimal]) -> dict[str, tuple[Decimal, Decimal]]:
    """Line ID → (stock, ordered) for lines that can't be delivered from stock. The same article on
    several lines uses the stock up in order."""
    left = dict(stock)
    short = {}
    for item in order.items:
        have = left.get(item.supplier_pid, Decimal(0))
        if have < item.quantity:
            short[item.line_id] = (max(have, Decimal(0)), item.quantity)
        left[item.supplier_pid] = have - item.quantity
    return short


def build_steps(order: GalaxusOrder, short: dict, config: Config, today: datetime) -> list[dict]:
    """The keystrokes after A3 has opened the Galaxus address (a3://adress/edit/<id>). Each step:
    keys (SendKeys syntax), pause in ms after it, a label for the log, save=True for saving and
    closing (Ctrl+S, Ctrl+W), which the robot leaves out in its test mode -NoSave."""
    steps: list[dict] = []

    def add(keys: str, label: str, pause: int = 100, save: bool = False) -> None:
        steps.append({"keys": keys, "pause": pause, "label": label, "save": save})

    add("{F6}", "Neuer Auftrag", 300)
    add("{ENTER}", "Ja, Ittigen")
    add(_order_date(order, today), "Bestelldatum (TTMMJJJJ)")
    add("{ENTER}", "Lieferdatum (A3-Vorgabe)")
    add(sendkeys_text(config.a3_entry_shipping) + "{ENTER}", "Versandart")
    add("0{ENTER}", "Porto")
    add(sendkeys_text(order.order_id) + "{ENTER}", "Referenz = Galaxus-Bestellnr.")
    add("{ENTER}", "Bemerkung")
    add("{ENTER}", "Zahlungsfrist (A3-Vorgabe)")
    add("a{ENTER}", "Auftragsbestätigung")
    add(sendkeys_text(config.a3_entry_note) + "{ENTER}", "Bemerkung intern")
    add("", "Positionen", 2000)
    for item in order.items:
        add(sendkeys_text(item.supplier_pid) + "{ENTER}", f"Artikel {item.supplier_pid}")
        add(_quantity(item.quantity) + "{ENTER}{ENTER}", "Anzahl")
        if item.line_id in short:
            add("{ENTER}0{ENTER}", "Liefermenge 0 (Rückstand)", 0)
        add("", "", 500)
        add("{ENTER}", "weiter zu Rabatt", 1000)
        add("{ENTER}", "Rabatt (A3-Wert behalten), neue Zeile")
    add("^s", "Speichern", 3000, save=True)
    # Close the saved order: while it is open in the robot's A3, it stays locked for everyone else.
    add("^w", "Auftrag schliessen", 1500, save=True)
    return steps


# --- fallback file for Alex's script ------------------------------------------------------------

def manual_file(order: GalaxusOrder, today: datetime) -> tuple[str, bytes]:
    """The order as GraphicArt_AG_TTMMJJJJ_<OrderId>.csv in the column layout of the Galaxus Excel
    files, so it can be dragged onto "Webshop - A3" (Alex's script reads columns A, C, D, E and
    takes the date and reference from the file name)."""
    def cell(text: str) -> str:
        return re.sub(r"[;\t\r\n\"]+", " ", text).strip()

    lines = ["Supplier article no;Manufacturer article no;Description;Price per unit;Quantity;Total;Currency;"
             "Galaxus article no"]
    for item in order.items:
        price = f"{item.price:.2f}" if item.price is not None else ""
        total = f"{item.line_amount:.2f}" if item.line_amount is not None else ""
        lines.append(";".join([cell(item.supplier_pid), "", cell(item.description), price,
                               _quantity(item.quantity), total, cell(order.currency), cell(item.buyer_pid)]))
    name = f"GraphicArt_AG_{_order_date(order, today)}_{order.order_id}.csv"
    return name, ("\r\n".join(lines) + "\r\n").encode("utf-8-sig")


# --- checking ---------------------------------------------------------------------------------

def _street(text: str) -> str:
    """For comparing only: "Industriestr. 11" = "Industriestrasse 11"."""
    text = text.casefold().replace("strasse", "str")  # casefold turns ß into ss
    return "".join(c for c in text if c.isalnum())


def _address_problems(order: GalaxusOrder, entered: EnteredOrder) -> list[str]:
    """A3 always takes the address stored with the customer, but Galaxus also has other warehouses."""
    wanted = order.delivery
    if (wanted.zip_code.strip() == entered.delivery_zip.strip()
            and _street(wanted.street) == _street(entered.delivery_street)):
        return []
    in_a3 = f"{entered.delivery_street}, {entered.delivery_zip} {entered.delivery_city}".strip(" ,")
    return [f"Lieferadresse: bestellt nach «{wanted.street}, {wanted.zip_code} {wanted.city}», "
            f"in A3 steht «{in_a3 or 'keine'}»"]


def compare(order: GalaxusOrder, entered: EnteredOrder, customer_id: str) -> list[str]:
    """What's different between the Galaxus order and the A3 order ([] = everything matches)."""
    problems = []
    if entered.customer_id != customer_id:
        problems.append(f"Kunde in A3 ist Adresse-ID {entered.customer_id}, erwartet {customer_id}")
    if entered.reference != order.order_id:
        problems.append(f"Referenz in A3 ist «{entered.reference}», erwartet {order.order_id}")
    if entered.status != "a":
        problems.append(f"Status in A3 ist «{entered.status}», erwartet a (Auftragsbestätigung)")
    problems += _address_problems(order, entered)
    wanted: Counter = Counter()
    for item in order.items:
        wanted[item.supplier_pid] += item.quantity
    got: Counter = Counter()
    for line in entered.lines:
        # A line typed with delivery quantity 0 may keep the amount as backorder.
        got[line.article] += line.quantity if line.quantity else line.backorder
    for article in sorted(set(wanted) | set(got)):
        if article not in got:
            problems.append(f"Artikel {article} fehlt in A3")
        elif article not in wanted:
            problems.append(f"Artikel {article} ist in A3, aber nicht in der Bestellung")
        elif wanted[article] != got[article]:
            problems.append(f"Artikel {article}: bestellt {_quantity(wanted[article])}, "
                            f"in A3 {_quantity(got[article])}")
    return problems


# --- result email -----------------------------------------------------------------------------

# Status box per result: colour, border, headline.
_BOX = {
    "done": ("#e8f5e9", "#2e7d32", "Neue Galaxus-Bestellung erfasst"),
    "check": ("#fff4e5", "#ed6c02", "Galaxus-Bestellung erfasst – bitte prüfen"),
    "manual": ("#fdecea", "#d32f2f", "Galaxus-Bestellung bitte von Hand erfassen"),
    "skipped": ("#f0f0f0", "#757575", "Galaxus-Bestellung nicht erfasst"),
}


def _date(text: str) -> str:
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").strftime("%d.%m.%Y")
    except ValueError:
        return text


def _money(value: Decimal | None) -> str:
    return f"{value:,.2f}".replace(",", "'") if value is not None else "–"


def _mail_content(job: "EntryJob", order: GalaxusOrder | None, entered: EnteredOrder | None) -> dict:
    """What the result email says, independent of plain text or HTML."""
    oid, nr = job.order_id, job.a3_order
    kind = job.mail_kind or job.status
    if kind == "done":
        subject = f"Neue Galaxus-Bestellung {oid} erfasst: A3-Auftrag {nr}"
        message = [f"In A3 erfasst als Auftrag {nr} (Auftragsbestätigung). Kunde, Referenz, Lieferadresse, Artikel "
                   "und Mengen "
                   "stimmen mit der Bestellung überein.",
                   "Bitte die Preise prüfen und den Auftrag an die Logistik geben."]
    elif kind == "check":
        subject = f"Galaxus-Bestellung {oid}: A3-Auftrag {nr} bitte prüfen"
        message = [f"In A3 erfasst als Auftrag {nr}, aber nicht alles stimmt mit der Bestellung überein:",
                   *[f"• {p}" for p in job.problems],
                   "Bitte den Auftrag in A3 korrigieren, oder löschen und von Hand neu erfassen."]
    elif kind == "skipped":
        subject = f"Galaxus-Bestellung {oid}: {job.reason}"
        message = [f"Nicht nochmals erfasst – {job.reason}.", "Falls das nicht stimmt, bitte von Hand erfassen."]
    else:
        subject = f"Galaxus-Bestellung {oid}: bitte von Hand in A3 erfassen"
        message = [f"Konnte nicht automatisch erfasst werden: {job.reason}.",
                   f"Bitte von Hand erfassen, mit Referenz {oid}. Am einfachsten: die angehängte CSV-Datei speichern "
                   "und auf die Verknüpfung «Webshop - A3» ziehen."]
    if job.leftovers:
        message.append(f"Achtung: Dabei ist in A3 ein unvollständiger Auftrag entstanden ({', '.join(job.leftovers)}). "
                       "Bitte prüfen und löschen.")

    facts = [("Galaxus-Bestellung", oid)]
    if order is not None:
        facts.append(("Bestelldatum", _date(order.order_date)))
    if job.dropped:
        facts.append(("Achtung", "Einen Teil der Bestellung hat Galaxus storniert. Unten stehen nur die übrigen Artikel, "
                      "die angehängte Original-Bestellung enthält noch alle."))
    if nr:
        facts.append(("A3-Auftrag", nr))
    if order is not None:
        where = {"warehouse_delivery": "Galaxus-Lager", "direct_delivery": "Direkt an Endkunde"}.get(
            order.delivery_type, "Lieferadresse")
        facts.append(("Lieferung", f"{where}: " + ", ".join(order.delivery.lines())))
        dates = sorted(i.delivery_date[:10] for i in order.items if i.delivery_date)
        if dates:
            facts.append(("Liefertermin", _date(dates[0])))
        notes = []
        if order.delivery_note_required:
            notes.append("Papier-Lieferschein verlangt")
        if order.collective_order:
            notes.append("Sammelbestellung")
        if order.saturday_delivery:
            notes.append("Samstagszustellung erlaubt")
        if order.end_customer_reference:
            notes.append(f"Endkunden-Referenz {order.end_customer_reference}")
        if notes:
            facts.append(("Hinweise", " · ".join(notes)))

    rows, total_a3 = [], Decimal(0)
    a3_lines = {}
    for line in entered.lines if entered else ():
        a3_lines.setdefault(line.article, line)
    for item in order.items if order is not None else ():
        line = a3_lines.get(item.supplier_pid)
        net = line.net_price if line else None
        hints = []
        if item.line_id in job.short:
            stock, _ = job.short[item.line_id]
            hints.append(f"Rückstand ({stock} an Lager)")
        if item.price is not None and net is not None and abs(item.price - net) > PRICE_TOLERANCE:
            hints.append("Preis abweichend")
        if net is not None:
            total_a3 += net * item.quantity
        rows.append({"article": item.supplier_pid, "text": item.description, "qty": _quantity(item.quantity),
                     "galaxus": _money(item.price), "a3": _money(net),
                     "a3_detail": f"{_money(line.price)} − {line.discount.normalize():f} %" if line and line.discount else "",
                     "hint": ", ".join(hints), "warn": "Preis abweichend" in hints})
    totals = None
    if order is not None:
        totals = (_money(order.total_amount), _money(total_a3) if entered else "")
    return {"subject": subject, "kind": kind, "message": message, "facts": facts, "rows": rows, "totals": totals,
            "with_a3": entered is not None, "currency": order.currency if order is not None else "CHF"}


def render_mail(job: "EntryJob", order: GalaxusOrder | None, entered: EnteredOrder | None) -> tuple[str, str, str]:
    """(subject, plain text, HTML) of the result email."""
    from html import escape

    c = _mail_content(job, order, entered)
    background, border, headline = _BOX[c["kind"]]

    # Plain text (mail programs without HTML, and the preview line).
    text = [headline.upper(), "", *c["message"], ""]
    width = max(len(k) for k, _ in c["facts"])
    text += [f"{k + ':':<{width + 1}} {v}" for k, v in c["facts"]]
    if c["rows"]:
        text += ["", "Positionen" + (" (Preise pro Stück, Galaxus / A3 netto):" if c["with_a3"] else ":")]
        for r in c["rows"]:
            prices = f"Galaxus {r['galaxus']}" + (f" / A3 {r['a3']}" if c["with_a3"] else "")
            hint = f"  ← {r['hint']}" if r["hint"] else ""
            text.append(f"  {r['qty']:>3} × {r['article']:<12} {r['text'][:40]:<40}  {prices}{hint}")
    if c["totals"]:
        text += ["", f"Bestellwert Galaxus: {c['totals'][0]} {c['currency']}"
                 + (f" · A3 netto: {c['totals'][1]} {c['currency']}" if c["with_a3"] else "") + " (exkl. MWST)"]
    text += ["", "Die Original-Bestellung von Galaxus ist angehängt.", "Automatisch erstellt von G-Track."]

    # HTML: tables and inline styles only (Outlook).
    cell = "padding:6px 10px;border-bottom:1px solid #e0e0e0;vertical-align:top;"
    num = cell + "text-align:right;white-space:nowrap;"
    head = "padding:6px 10px;background:#f5f5f5;border-bottom:2px solid #d0d0d0;text-align:left;font-weight:600;"
    html = [f'<div style="font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#222;max-width:760px;">',
            f'<div style="background:{background};border-left:5px solid {border};padding:12px 16px;margin-bottom:18px;">',
            f'<div style="font-size:18px;font-weight:600;margin-bottom:6px;">{escape(headline)}</div>']
    html += [f'<div style="margin:4px 0;">{escape(m)}</div>' for m in c["message"]]
    html.append("</div>")
    html.append('<table style="border-collapse:collapse;margin-bottom:18px;">')
    for k, v in c["facts"]:
        strong = "font-weight:600;" if k in ("Galaxus-Bestellung", "A3-Auftrag") else ""
        html.append(f'<tr><td style="padding:3px 16px 3px 0;color:#666;white-space:nowrap;">{escape(k)}</td>'
                    f'<td style="padding:3px 0;{strong}">{escape(v)}</td></tr>')
    html.append("</table>")
    if c["rows"]:
        html.append('<table style="border-collapse:collapse;width:100%;">')
        html.append(f'<tr><th style="{head}">Artikel</th><th style="{head}">Bezeichnung</th>'
                    f'<th style="{head}text-align:right;">Menge</th><th style="{head}text-align:right;">Galaxus</th>'
                    + (f'<th style="{head}text-align:right;">A3 netto</th>' if c["with_a3"] else "")
                    + f'<th style="{head}">Hinweis</th></tr>')
        for r in c["rows"]:
            warn = "color:#d32f2f;font-weight:600;" if r["warn"] else ""
            detail = (f'<div style="font-size:11px;color:#888;">{escape(r["a3_detail"])}</div>'
                      if r["a3_detail"] else "")
            html.append(f'<tr><td style="{cell}white-space:nowrap;">{escape(r["article"])}</td>'
                        f'<td style="{cell}">{escape(r["text"])}</td><td style="{num}">{escape(r["qty"])}</td>'
                        f'<td style="{num}{warn}">{escape(r["galaxus"])}</td>'
                        + (f'<td style="{num}{warn}">{escape(r["a3"])}{detail}</td>' if c["with_a3"] else "")
                        + f'<td style="{cell}color:#b26a00;">{escape(r["hint"])}</td></tr>')
        if c["totals"]:
            span = 3
            html.append(f'<tr><td colspan="{span}" style="{cell}font-weight:600;border-bottom:none;">'
                        f'Bestellwert exkl. MWST ({escape(c["currency"])})</td>'
                        f'<td style="{num}font-weight:600;border-bottom:none;">{escape(c["totals"][0])}</td>'
                        + (f'<td style="{num}font-weight:600;border-bottom:none;">{escape(c["totals"][1])}</td>'
                           if c["with_a3"] else "")
                        + f'<td style="{cell}border-bottom:none;"></td></tr>')
        html.append("</table>")
        if c["with_a3"]:
            html.append('<div style="font-size:12px;color:#888;margin-top:6px;">Preise pro Stück. '
                        'A3 netto = A3-Preis minus Kundenrabatt.</div>')
    html.append('<div style="font-size:12px;color:#888;margin-top:18px;border-top:1px solid #e0e0e0;padding-top:8px;">'
                'Die Original-Bestellung von Galaxus ist angehängt. Automatisch erstellt von G-Track.</div></div>')
    return c["subject"], "\n".join(text), "\n".join(html)


# --- queue ------------------------------------------------------------------------------------

@dataclass
class EntryJob:
    order_id: str
    file_name: str  # in galaxus/ordp/
    received_at: str
    status: str = "waiting"
    attempt: int = 0
    taken_at: str = ""
    reported_at: str = ""
    robot_ok: bool = False
    robot_message: str = ""
    checks: int = 0
    a3_order: str = ""
    reason: str = ""
    problems: list[str] = field(default_factory=list)
    leftovers: list[str] = field(default_factory=list)
    short: dict[str, list[str]] = field(default_factory=dict)  # line ID → [stock, ordered]
    mail_kind: str = ""  # done / check / manual / skipped, once the result is known
    mailed_at: str = ""
    mail_attempts: int = 0
    cancelled: bool = False  # Galaxus cancelled the whole order
    dropped: list[str] = field(default_factory=list)  # line IDs cancelled for good: never entered
    history: list[str] = field(default_factory=list)

    @property
    def job_id(self) -> str:
        return f"{self.order_id}-{self.attempt}"


class EntryQueue:
    """Thread-safe: the HTTP threads call take/report, the queue's own thread ticks."""

    def __init__(self, config: Config, repository: EntryRepository, path: Path, ordp_folder: Path,
                 sender: Sender | None = None, on_event: Callable[[str], None] = lambda text: None,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        self.config = config
        self._repository = repository
        self._path = path
        self._ordp_folder = ordp_folder
        self._sender = sender
        self._on_event = on_event
        self._clock = clock
        self._lock = threading.Lock()
        self._jobs: dict[str, EntryJob] = {}
        self._robot_seen: datetime | None = None
        self._robot_missing_reported = False
        self._started = clock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._load()

    @property
    def enabled(self) -> bool:
        return self.config.a3_entry_enabled

    def jobs(self) -> list[EntryJob]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda j: j.received_at, reverse=True)

    # --- from the order inbox ----------------------------------------------------------------

    def add(self, order_id: str, file_name: str) -> None:
        now = self._stamp()
        with self._lock:
            if order_id in self._jobs:
                return
            self._jobs[order_id] = EntryJob(order_id, file_name, now, history=[f"{now} received"])
            self._save()
        log.info("A3 entry: Galaxus order %s queued", order_id)

    def cancel(self, order_id: str) -> str:
        """Galaxus cancelled the whole order: don't type it (any more). Returns "removed" (it was still
        waiting), "running" (being typed or checked right now) or "" (finished, or not known here).
        The cancellation email (gtrack/canp.py) reports it, so "removed" sends none from here."""
        with self._lock:
            job = self._jobs.get(order_id)
            if job is None or job.status in FINAL:
                return ""
            job.cancelled = True
            waiting = job.status == "waiting"
            job.history.append(f"{self._stamp()} cancelled by Galaxus")
            self._save()
        if waiting:
            self._drop_cancelled(job)
        return "removed" if waiting else "running"

    def restore(self, order_id: str, dropped: list[str]) -> bool:
        """We refused the cancellation, except for the `dropped` lines: an order that was taken out goes
        back into the queue without them. True if so. take() still checks that it isn't in A3 meanwhile.
        If it was already being typed, the check afterwards reports the dropped lines as too many."""
        with self._lock:
            job = self._jobs.get(order_id)
            if job is None or not job.cancelled:
                return False
            job.cancelled, job.dropped = False, list(dropped)
            if job.status != "skipped":
                self._save()
                return False
            now = self._stamp()
            self._jobs[order_id] = EntryJob(order_id, job.file_name, now, attempt=job.attempt, dropped=job.dropped, history=[
                *job.history, f"{now} cancellation refused, queued again"])
            self._save()
        return True

    def _drop_cancelled(self, job: EntryJob) -> None:
        with self._lock:
            job.mail_attempts = MAIL_RETRIES  # the cancellation email says it all
        self._finish(job, "skipped", "von Galaxus storniert")

    # --- robot API ---------------------------------------------------------------------------

    def take(self) -> dict | None:
        """The next order for the robot, with its keystrokes; None if there is nothing to do."""
        now = self._clock()
        with self._lock:
            self._robot_seen = now
            back = self._robot_missing_reported
            self._robot_missing_reported = False
            if any(j.status == "typing" for j in self._jobs.values()):
                return None  # one at a time
            waiting = sorted((j for j in self._jobs.values() if j.status == "waiting"), key=lambda j: j.received_at)
        if back:
            self._on_event("A3-Roboter meldet sich wieder.")
        for job in waiting:
            order = self._order(job)
            if order is None:
                self._finish(job, "manual", "Bestellungsdatei nicht lesbar")
                continue
            try:
                reason, short = self._prepare(order)
            except Exception as exc:  # database unreachable: the robot asks again shortly
                log.warning("A3 entry: preparing order %s failed: %s", job.order_id, exc)
                return None
            if reason:
                status = "skipped" if reason.startswith("schon in A3") else "manual"
                self._finish(job, status, reason)
                continue
            with self._lock:
                if job.status != "waiting":
                    continue
                job.status, job.attempt = "typing", job.attempt + 1
                job.taken_at = now.isoformat(timespec="seconds")
                job.robot_ok, job.robot_message, job.checks = False, "", 0
                job.short = {k: [_quantity(v[0]), _quantity(v[1])] for k, v in short.items()}
                job.history.append(f"{job.taken_at} robot attempt {job.attempt}")
                self._save()
            log.info("A3 entry: order %s handed to the robot (attempt %d)", job.order_id, job.attempt)
            return {"id": job.job_id, "orderId": job.order_id,
                    "url": f"a3://adress/edit/{self.config.a3_entry_address_id}",
                    "windowTitle": "Adresse", "steps": build_steps(order, short, self.config, now)}
        return None

    def report(self, job_id: str, ok: bool, message: str) -> bool:
        """The robot's result. False for an unknown or stale job ID."""
        now = self._stamp()
        with self._lock:
            self._robot_seen = self._clock()
            job = next((j for j in self._jobs.values() if j.job_id == job_id and j.status == "typing"), None)
            if job is None:
                return False
            job.status, job.reported_at = "checking", now
            job.robot_ok, job.robot_message = bool(ok), (message or "")[:1000]
            job.history.append(f"{now} robot {'ok' if ok else 'failed'}: {job.robot_message[:200]}".rstrip())
            self._save()
        log.info("A3 entry: robot reports %s for order %s: %s", "ok" if ok else "failure", job.order_id, message)
        return True

    # --- background --------------------------------------------------------------------------

    def tick(self) -> None:
        if not self.enabled:
            return
        now = self._clock()
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            if job.status == "typing" and now - datetime.fromisoformat(job.taken_at) > TYPING_TIMEOUT:
                with self._lock:
                    job.status, job.reported_at = "checking", now.isoformat(timespec="seconds")
                    job.robot_ok, job.robot_message = False, "Roboter hat sich nicht zurückgemeldet"
                    job.history.append(f"{job.reported_at} robot timeout")
                    self._save()
            if job.status == "checking":
                due = datetime.fromisoformat(job.reported_at) + CHECK_INTERVAL * job.checks
                if now >= due:
                    self._check(job)
            elif job.status == "waiting" and now - datetime.fromisoformat(job.received_at) > ROBOT_GRACE:
                seen = (f"zuletzt gemeldet {self._robot_seen:%d.%m. %H:%M}" if self._robot_seen
                        else "seit dem Start von G-Track nicht gemeldet")
                self._finish(job, "manual", f"A3-Roboter hat die Bestellung nicht abgeholt ({seen})")
            if job.status in FINAL and not job.mailed_at and job.mail_attempts < MAIL_RETRIES:
                self._mail(job)
        self._watch_robot(now)

    def _watch_robot(self, now: datetime) -> None:
        last = self._robot_seen or self._started
        if now - last > ROBOT_SILENT and not self._robot_missing_reported:
            self._robot_missing_reported = True
            self._on_event("A3-Roboter meldet sich nicht (VFS-01, Benutzer gtrack.a3 angemeldet?) – "
                           "neue Galaxus-Bestellungen gehen bis dahin zum Erfassen von Hand an "
                           f"{self.config.ordp_notify_email or 'niemanden (ordp_notify_email leer)'}.")

    # --- preparing and checking --------------------------------------------------------------

    def _prepare(self, order: GalaxusOrder) -> tuple[str, dict]:
        """("", backorders) if the robot may type the order, else (reason, {})."""
        if order.delivery_type == "direct_delivery":
            return "Direktlieferung an einen Endkunden – die Lieferadresse muss von Hand erfasst werden", {}
        if not order.order_id.isdigit():
            return f"Bestellnummer «{order.order_id}» ist keine Galaxus-Nummer", {}
        if not order.items:
            return "Bestellung ohne Positionen", {}
        odd = [i.line_id for i in order.items
               if not i.supplier_pid or i.quantity <= 0 or i.quantity != i.quantity.to_integral_value()]
        if odd:
            return f"Position(en) {', '.join(odd)} ohne Artikelnummer oder mit ungültiger Menge", {}
        existing = self._repository.entry_orders_with_reference(order.order_id, self.config.a3_entry_address_id)
        if existing:
            return f"schon in A3: Auftrag {', '.join(existing)}", {}
        stock = self._repository.entry_stock(sorted({i.supplier_pid for i in order.items}))
        missing = sorted({i.supplier_pid for i in order.items} - set(stock))
        if missing:
            return f"Artikel nicht in A3 (oder gesperrt): {', '.join(missing)}", {}
        return "", backorders(order, stock)

    def _check(self, job: EntryJob) -> None:
        order = self._order(job)
        try:
            found = self._repository.entry_orders_with_reference(job.order_id, self.config.a3_entry_address_id)
            since = datetime.fromisoformat(job.taken_at) - timedelta(minutes=1)
            by_robot = self._repository.entry_orders_saved_by(self.config.a3_robot_user.lower(), since)
            entered = [self._repository.entered_order(n) for n in found]
            # `since` reaches back into the robot's previous order: that one is not a leftover of this job.
            with self._lock:
                other_ids = set(self._jobs) - {job.order_id}
            saved = {n: self._repository.entered_order(n) for n in by_robot if n not in found}
            others = {n for n, e in saved.items() if e is not None and e.reference.strip() in other_ids}
        except Exception as exc:
            log.warning("A3 entry: checking order %s failed: %s", job.order_id, exc)
            with self._lock:
                job.checks += 1
                self._save()
            if job.checks >= CHECK_TRIES * 3:
                self._finish(job, "manual", f"A3-Datenbank nicht erreichbar beim Prüfen ({exc})")
            return
        leftovers = [n for n in by_robot if n not in found and n not in others]
        entered = [e for e in entered if e is not None]

        if len(entered) == 1 and order is not None:
            problems = compare(order, entered[0], self.config.a3_entry_address_id)
            with self._lock:
                job.a3_order, job.leftovers = entered[0].order_number, leftovers
            if job.cancelled:
                self._finish(job, "check", "von Galaxus storniert",
                             ["Galaxus hat die Bestellung storniert: Auftrag in A3 löschen, nicht ausliefern"])
            elif problems:
                self._finish(job, "check", "A3-Auftrag weicht von der Bestellung ab", problems)
            else:
                self._finish(job, "done", "")
            return
        if len(entered) > 1:
            with self._lock:
                job.a3_order, job.leftovers = ", ".join(e.order_number for e in entered), leftovers
            self._finish(job, "check", f"mehrere A3-Aufträge mit Referenz {job.order_id}")
            return

        # Nothing with this reference (yet).
        with self._lock:
            job.checks += 1
            job.leftovers = leftovers
            self._save()
        if job.robot_ok and job.checks < CHECK_TRIES:
            return  # look again shortly
        if job.cancelled:
            if leftovers:
                self._finish(job, "skipped", "von Galaxus storniert")  # with email: they must be deleted
            else:
                self._drop_cancelled(job)
            return
        if not leftovers and job.attempt < MAX_ATTEMPTS:
            with self._lock:
                job.status = "waiting"
                job.history.append(f"{self._stamp()} nothing in A3, trying again")
                self._save()
            log.info("A3 entry: order %s not in A3 after attempt %d, trying again", job.order_id, job.attempt)
            return
        reason = job.robot_message or "Auftrag nach dem Speichern nicht in A3 gefunden"
        self._finish(job, "manual", f"A3-Roboter: {reason}")

    def _finish(self, job: EntryJob, status: str, reason: str, problems: list[str] | None = None) -> None:
        with self._lock:
            job.status, job.reason, job.problems, job.mail_kind = status, reason, list(problems or []), status
            job.history.append(f"{self._stamp()} {status} {reason}".rstrip())
            self._save()
        texts = {
            "done": f"Galaxus-Bestellung {job.order_id} in A3 erfasst: Auftrag {job.a3_order}.",
            "check": f"Galaxus-Bestellung {job.order_id}: A3-Auftrag {job.a3_order} bitte prüfen – {reason}.",
            "manual": f"Galaxus-Bestellung {job.order_id} bitte von Hand in A3 erfassen – {reason}.",
            "skipped": f"Galaxus-Bestellung {job.order_id} nicht erfasst – {reason}.",
        }
        log.info("A3 entry: order %s %s %s", job.order_id, status, reason)
        self._on_event(texts[status])

    # --- email -------------------------------------------------------------------------------

    def _mail(self, job: EntryJob) -> None:
        recipients = split_addresses(self.config.ordp_notify_email)
        if not recipients or self._sender is None:
            with self._lock:
                job.mail_attempts = MAIL_RETRIES  # nobody to tell; the window event was shown
                self._save()
            return
        order = self._order(job)
        message = EmailMessage()
        message["From"] = self.config.mail_from
        message["To"] = ", ".join(recipients)
        message["Subject"], text, html = self._mail_text(job, order)
        message.set_content(text)
        message.add_alternative(html, subtype="html")
        raw = self._raw(job)
        if raw is not None:
            message.add_attachment(raw, maintype="application", subtype="xml", filename=job.file_name)
        if job.mail_kind == "manual" and order is not None:
            name, data = manual_file(order, self._clock())
            message.add_attachment(data, maintype="text", subtype="csv", filename=name)
        try:
            self._sender.send(message)
        except Exception as exc:
            with self._lock:
                job.mail_attempts += 1
                self._save()
            log.warning("A3 entry: mail for order %s failed (%d): %s", job.order_id, job.mail_attempts, exc)
            if job.mail_attempts == 1:
                self._on_event(f"Galaxus: Mail zur Bestellung {job.order_id} nicht gesendet (wird wiederholt) – {exc}")
            return
        with self._lock:
            job.mailed_at = self._stamp()
            self._save()

    def _mail_text(self, job: EntryJob, order: GalaxusOrder | None) -> tuple[str, str, str]:
        entered = None
        if job.a3_order and "," not in job.a3_order:
            try:
                entered = self._repository.entered_order(job.a3_order)
            except Exception as exc:
                log.warning("A3 entry: order %s not read for the mail: %s", job.a3_order, exc)
        return render_mail(job, order, entered)

    # --- internals ---------------------------------------------------------------------------

    def _raw(self, job: EntryJob) -> bytes | None:
        try:
            return (self._ordp_folder / job.file_name).read_bytes()
        except OSError:
            return None

    def _order(self, job: EntryJob) -> GalaxusOrder | None:
        raw = self._raw(job)
        if raw is None:
            return None
        try:
            order = parse_order(raw)
        except OrderParseError:
            return None
        if not job.dropped:
            return order
        items = tuple(i for i in order.items if i.line_id not in job.dropped)
        amounts = [i.line_amount for i in items]
        return replace(order, items=items, total_amount=None if None in amounts else sum(amounts, Decimal(0)))

    def _stamp(self) -> str:
        return self._clock().isoformat(timespec="seconds")

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            log.error("A3 entry list %s unreadable: %s", self._path, exc)
            self._on_event(f"A3-Erfassung: Liste {self._path} unlesbar – bitte prüfen.")
            return
        cutoff = (self._clock() - timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds")
        for item in data if isinstance(data, list) else []:
            try:
                job = EntryJob(**item)
            except TypeError:
                continue
            if job.received_at < cutoff:
                continue
            if job.status == "typing":  # G-Track restarted while the robot typed: check what's there
                job.status, job.reported_at = "checking", self._stamp()
                job.robot_ok, job.robot_message = False, "G-Track wurde während der Erfassung neu gestartet"
            self._jobs[job.order_id] = job

    def _save(self) -> None:
        """Caller holds the lock."""
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(j) for j in self._jobs.values()], indent=1, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(self._path)

    def start(self) -> None:
        if self._thread:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="gtrack-a3entry", daemon=True)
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
                log.exception("A3 entry tick failed")
            if self._stop.wait(TICK_S):
                return


def describe(config: Config) -> str:
    return "A3-Erfassung: an (Roboter)" if config.a3_entry_enabled else "A3-Erfassung: aus"
