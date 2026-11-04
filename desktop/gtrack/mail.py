"""Customer emails with the tracking link.

When a number is assigned and the phone asks for it ("notify"), the email is queued, not sent:
emails collected during the day go out at mail_send_time (17:00); later assignments go out
mail_delay_minutes after the assignment. Until then the phone can cancel it, and an undo cancels it
too. All numbers of an order that are due together go into one email.

Who gets one (decided again at sending, from fresh ERP data):
- Swiss Post numbers: always.
- DPD numbers: only DPD Classic. DPD Comfort sends its own notifications, a second email from us
  would confuse. The shipping method (do_stamm.o2_spedition, free text) decides first; if it says
  neither Classic nor Comfort, the service code on the DPD label decides (dpd_classic_service_codes).
- Other carriers: none.
Recipients: the delivery address's email, else the customer's; fields with several addresses are
split. Language from the customer (adresse.a1_sprache: d / f / e), German otherwise.

The queue is kept in mail_queue.json next to config.json, so it survives restarts. Sent numbers are
remembered (MAIL_KEEP_DAYS): assigning a number again never sends a second email for it.
In test mode every email goes only to mail_test_recipient, with the real recipients noted on top.
"""

from __future__ import annotations

import html
import json
import logging
import re
import smtplib
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, time as dtime, timedelta
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path
from typing import Callable, Protocol

from .carriers import CARRIERS, Carrier, detect_carrier, tracking_url
from .config import Config

log = logging.getLogger(__name__)

TICK_S = 30
RETRY_AFTER = timedelta(minutes=5)
MAX_ATTEMPTS = 6
MAIL_KEEP_DAYS = 60
COMPANY = "GraphicArt AG"

_ADDRESS_SPLIT = re.compile(r"[;,\s]+")
_VALID_ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


@dataclass(frozen=True)
class MailInfo:
    delivery_email: str
    customer_email: str
    language: str  # 'd', 'f', 'e' (adresse.a1_sprache)
    shipping: str  # do_stamm.o2_spedition


class MailRepository(Protocol):
    def mail_info(self, order_number: str) -> MailInfo | None: ...


class MailSender(Protocol):
    def send(self, message: EmailMessage) -> None: ...


# --- rules ------------------------------------------------------------------------------------

def recipients(info: MailInfo) -> list[str]:
    """Valid addresses of the delivery email, else of the customer email (several per field allowed)."""
    for field_value in (info.delivery_email, info.customer_email):
        found = list(dict.fromkeys(
            part for part in _ADDRESS_SPLIT.split(field_value or "") if _VALID_ADDRESS.match(part)))
        if found:
            return found
    return []


def skip_reason(number: str, info: MailInfo, service_code: str, classic_codes: list[str]) -> str:
    """Why this number gets no email ("" = it gets one)."""
    carrier = detect_carrier(number)
    if carrier == Carrier.DPD:
        shipping = info.shipping.strip().upper()
        if shipping.startswith("DPD COMFORT"):
            return "dpd_comfort"
        if not shipping.startswith("DPD CLASSIC") and service_code not in classic_codes:
            return "dpd_not_classic"
    elif carrier != Carrier.POST:
        return "unknown_carrier"
    if not recipients(info):
        return "no_email"
    return ""


def send_time(now: datetime, send_at: dtime, delay: timedelta) -> datetime:
    """Today at the send time, or after the delay once that has passed."""
    batch = datetime.combine(now.date(), send_at)
    return batch if now < batch else now + delay


# --- texts (drafts) ---------------------------------------------------------------------------

_TEXTS = {
    "d": {
        "subject": "Ihre Bestellung {order} ist unterwegs",
        "greeting": "Guten Tag",
        "intro_one": "Ihre Bestellung {order} hat unser Lager verlassen. Sie können die Sendung hier verfolgen:",
        "intro_many": "Ihre Bestellung {order} hat unser Lager verlassen. Sie können die Sendungen hier verfolgen:",
        "questions": "Bei Fragen antworten Sie einfach auf diese E-Mail.",
        "closing": "Freundliche Grüsse",
        "parcel": "Paket",
    },
    "f": {
        "subject": "Votre commande {order} est en route",
        "greeting": "Bonjour",
        "intro_one": "Votre commande {order} a quitté notre entrepôt. Vous pouvez suivre votre colis ici :",
        "intro_many": "Votre commande {order} a quitté notre entrepôt. Vous pouvez suivre vos colis ici :",
        "questions": "Pour toute question, il vous suffit de répondre à cet e-mail.",
        "closing": "Meilleures salutations",
        "parcel": "Colis",
    },
    "e": {
        "subject": "Your order {order} is on its way",
        "greeting": "Hello",
        "intro_one": "Your order {order} has left our warehouse. You can track your parcel here:",
        "intro_many": "Your order {order} has left our warehouse. You can track your parcels here:",
        "questions": "If you have any questions, simply reply to this email.",
        "closing": "Kind regards",
        "parcel": "Parcel",
    },
}


def render(language: str, order_number: str, numbers: list[str], note: str = "") -> tuple[str, str, str]:
    """(subject, plain text, HTML) in the customer's language. `note` goes on top (test mode)."""
    t = _TEXTS.get(language, _TEXTS["d"])
    intro = (t["intro_one"] if len(numbers) == 1 else t["intro_many"]).format(order=order_number)
    lines = []
    for number in numbers:
        carrier = CARRIERS.get(detect_carrier(number))
        lines.append((f"{carrier.name if carrier else t['parcel']} {number}", tracking_url(number) or ""))

    text = "\n".join([*([note, ""] if note else []), t["greeting"], "", intro, "",
                      *(f"{label}: {url}" for label, url in lines), "",
                      t["questions"], "", t["closing"], COMPANY, ""])
    e = html.escape
    items = "".join(f'<li><a href="{e(url)}">{e(label)}</a></li>' for label, url in lines)
    body = (f"{f'<p><b>{e(note)}</b></p>' if note else ''}"
            f"<p>{e(t['greeting'])}</p><p>{e(intro)}</p><ul>{items}</ul>"
            f"<p>{e(t['questions'])}</p><p>{e(t['closing'])}<br>{e(COMPANY)}</p>")
    html_text = f'<!doctype html><html><body style="font-family:Arial,sans-serif;font-size:14px">{body}</body></html>'
    return t["subject"].format(order=order_number), text, html_text


# --- queue ------------------------------------------------------------------------------------

@dataclass
class MailRecord:
    """One tracking number's email. status: pending, sent, cancelled, skipped, failed."""

    order_number: str
    tracking_number: str
    actor: str
    service_code: str
    created_at: str
    send_at: str
    status: str = "pending"
    reason: str = ""
    sent_at: str = ""
    attempts: int = 0

    def to_json(self) -> dict:
        return {"status": self.status, "sendAt": self.send_at or None, "sentAt": self.sent_at or None,
                "reason": self.reason or None}


NO_MAIL = {"status": "none", "sendAt": None, "sentAt": None, "reason": None}


class SmtpSender:
    def __init__(self, config: Config) -> None:
        self.config = config

    def send(self, message: EmailMessage) -> None:
        c = self.config
        with smtplib.SMTP(c.smtp_server, c.smtp_port, local_hostname=c.smtp_local_hostname or None,
                          timeout=30) as smtp:
            if c.smtp_starttls:
                smtp.starttls()
            if c.smtp_user:
                smtp.login(c.smtp_user, c.smtp_password)
            smtp.send_message(message)


class MailQueue:
    """Thread-safe. `tick()` sends what is due; `start()` runs it in a background thread."""

    def __init__(self, config: Config, repository: MailRepository, sender: MailSender, path: Path,
                 on_event: Callable[[str], None] = lambda text: None,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        self.config = config
        self._repository = repository
        self._sender = sender
        self._path = path
        self._on_event = on_event
        self._clock = clock
        self._lock = threading.Lock()
        self._records: dict[tuple[str, str], MailRecord] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._load()

    @property
    def enabled(self) -> bool:
        return self.config.mail_enabled

    @property
    def test_mode(self) -> bool:
        return self.config.mail_test_mode

    def state(self) -> dict:
        """What the phone needs to know: does the server send emails at all?"""
        return {"enabled": self.enabled, "testMode": self.test_mode}

    # --- requests from the API ---------------------------------------------------------------

    def request(self, order_number: str, tracking_number: str, actor: str, service_code: str = "") -> dict:
        """The phone asked for an email for this number. Returns its mail status."""
        if not self.enabled:
            return dict(NO_MAIL)
        key = (order_number, tracking_number)
        now = self._clock()
        with self._lock:
            existing = self._records.get(key)
            if existing and existing.status in ("pending", "sent"):
                return existing.to_json()  # retry, or assigned again: never a second email
        # A quick check now, so the phone can say right away when there will be no email. Decided
        # again when sending; if the database is unreachable now, that check is all there is.
        reason = ""
        try:
            info = self._repository.mail_info(order_number)
            reason = skip_reason(tracking_number, info, service_code, self._classic_codes()) if info else "unknown_order"
        except Exception as exc:
            log.warning("Mail check for order %s failed, deciding when sending: %s", order_number, exc)
        record = MailRecord(order_number, tracking_number, actor, service_code, created_at=now.isoformat(timespec="seconds"),
                            send_at="" if reason else self._send_time(now).isoformat(timespec="seconds"),
                            status="skipped" if reason else "pending", reason=reason)
        with self._lock:
            self._records[key] = record
            self._save()
        log.info("Mail for %s in order %s: %s", tracking_number, order_number,
                 f"none ({reason})" if reason else f"queued for {record.send_at}")
        return record.to_json()

    def cancel(self, order_number: str, tracking_number: str) -> dict:
        """Phone cancelled it, or the number was undone. Only pending emails can be cancelled."""
        with self._lock:
            record = self._records.get((order_number, tracking_number))
            if record is None:
                return dict(NO_MAIL)
            if record.status == "pending":
                record.status = "cancelled"
                record.reason = "cancelled"
                self._save()
                log.info("Mail for %s in order %s cancelled", tracking_number, order_number)
            return record.to_json()

    def preview(self, number: str, info: MailInfo, service_code: str = "") -> dict:
        """Would this number get an email for this order? For the order list, so the phone only asks
        where an email is possible and can warn when the customer has no address. Sending decides again."""
        reason = skip_reason(number, info, service_code, self._classic_codes())
        return {"possible": not reason, "reason": reason or None}

    def status(self, order_number: str, tracking_number: str) -> dict:
        with self._lock:
            record = self._records.get((order_number, tracking_number))
            return record.to_json() if record else dict(NO_MAIL)

    # --- sending -----------------------------------------------------------------------------

    def tick(self) -> None:
        if not self.enabled:
            return
        now = self._clock()
        due: dict[str, list[MailRecord]] = {}
        with self._lock:
            for record in self._records.values():
                if record.status == "pending" and record.send_at <= now.isoformat(timespec="seconds"):
                    due.setdefault(record.order_number, []).append(record)
        for order_number, records in due.items():
            self._send_order(order_number, records, now)

    def _send_order(self, order_number: str, records: list[MailRecord], now: datetime) -> None:
        try:
            info = self._repository.mail_info(order_number)
        except Exception as exc:
            log.warning("Mail for order %s: database unreachable, trying again: %s", order_number, exc)
            return
        classic = self._classic_codes()
        to_send = []
        with self._lock:
            for record in records:
                if record.status != "pending":  # cancelled meanwhile
                    continue
                reason = skip_reason(record.tracking_number, info, record.service_code, classic) if info else "unknown_order"
                if reason:
                    record.status, record.reason = "skipped", reason
                else:
                    to_send.append(record)
            self._save()
        if not to_send or info is None:
            return

        to = recipients(info)
        message = self._message(order_number, [r.tracking_number for r in to_send], info.language, to)
        if message is None:
            return
        try:
            self._sender.send(message)
        except Exception as exc:
            with self._lock:
                for record in to_send:
                    record.attempts += 1
                    if record.attempts >= MAX_ATTEMPTS:
                        record.status, record.reason = "failed", str(exc)[:200]
                    else:
                        record.send_at = (now + RETRY_AFTER).isoformat(timespec="seconds")
                self._save()
            log.warning("Sending the mail for order %s failed (attempt %d): %s", order_number, to_send[0].attempts, exc)
            if to_send[0].status == "failed":
                self._on_event(f"Tracking-Mail für Auftrag {order_number} konnte nicht gesendet werden: {exc}")
            return

        with self._lock:
            for record in to_send:
                record.status, record.sent_at = "sent", now.isoformat(timespec="seconds")
            self._save()
        numbers = ", ".join(r.tracking_number for r in to_send)
        prefix = "[Test] " if self.test_mode else ""
        log.info("%sMail for order %s sent to %d recipient(s): %s", prefix, order_number, len(to), numbers)
        self._on_event(f"{prefix}Tracking-Mail für Auftrag {order_number} gesendet ({numbers})")

    def _message(self, order_number: str, numbers: list[str], language: str, to: list[str]) -> EmailMessage | None:
        c = self.config
        note = ""
        if c.mail_test_mode:
            if not c.mail_test_recipient:
                log.warning("Mail test mode without mail_test_recipient: mail for order %s not sent", order_number)
                return None
            note = f"TESTMODUS – echte Empfänger: {', '.join(to)}"
        subject, text, html_text = render(language, order_number, numbers, note)
        if note:
            subject = f"[TEST] {subject}"
            to = [c.mail_test_recipient]
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = c.mail_from
        message["To"] = ", ".join(to)
        if c.mail_reply_to:
            message["Reply-To"] = c.mail_reply_to
        message["Message-ID"] = make_msgid(domain=(c.mail_from.rpartition("@")[2] or None))
        message.set_content(text)
        message.add_alternative(html_text, subtype="html")
        return message

    # --- internals ---------------------------------------------------------------------------

    def _classic_codes(self) -> list[str]:
        return [str(code).strip() for code in self.config.dpd_classic_service_codes]

    def _send_time(self, now: datetime) -> datetime:
        try:
            hour, minute = (int(part) for part in self.config.mail_send_time.split(":"))
            at = dtime(hour, minute)
        except ValueError:
            at = dtime(17, 0)
        return send_time(now, at, timedelta(minutes=self.config.mail_delay_minutes))

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            log.warning("Mail queue %s unreadable, starting empty: %s", self._path, exc)
            return
        cutoff = (self._clock() - timedelta(days=MAIL_KEEP_DAYS)).isoformat(timespec="seconds")
        for item in data if isinstance(data, list) else []:
            try:
                record = MailRecord(**item)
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
        self._thread = threading.Thread(target=self._run, name="gtrack-mail", daemon=True)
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
                log.exception("Mail queue tick failed")


def describe(config: Config) -> str:
    """One line for the log / window: are customer emails on?"""
    if not config.mail_enabled:
        return "Tracking-Mails: aus"
    if config.mail_test_mode:
        return f"Tracking-Mails: Testmodus (nur an {config.mail_test_recipient or '– kein Testempfänger –'})"
    return "Tracking-Mails: live"
