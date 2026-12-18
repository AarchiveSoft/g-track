"""Customer emails with the tracking link.

When a number is assigned and the phone asks for it ("notify"), the email is queued, not sent:
all emails of the day go out together at mail_send_time (18:00, after work); a number assigned
after that goes out at that time the next day. Until then the phone can cancel it, and an undo
cancels it too. All numbers of an order that are due together go into one email.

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
In live mode mail_copy_to gets a copy of every customer email, for checking. It is an email of its
own, sent afterwards: the customer never sees it, and a failed copy never affects the customer's.
"""

from __future__ import annotations

import json
import logging
import re
import smtplib
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, time as dtime, timedelta
from functools import lru_cache
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path
from typing import Callable, Protocol

from resource_utils import resource_path

from .carriers import Carrier, detect_carrier, tracking_url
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
    def send(self, message: EmailMessage) -> dict | None:
        """Hands the message to the mail server. Returns the recipients it refused (others got it)."""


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


def send_time(now: datetime, send_at: dtime) -> datetime:
    """Today at the send time, or tomorrow at that time once it has passed."""
    batch = datetime.combine(now.date(), send_at)
    return batch if now < batch else batch + timedelta(days=1)


# --- texts ------------------------------------------------------------------------------------
# The layout is assets/Mailing/tracking_email.html (Jinja2); these are the words that go into it.
# "{order}" is the order number; in intro_* it is shown in bold.

TEMPLATE = Path("assets/Mailing/tracking_email.html")
LOGO_URL = "https://www.graphicart.ch/shop/images/logos/ga-logo-rgb.png"

_TEXTS = {
    "d": {
        "html_language": "de",
        "subject": "Ihre Bestellung {order} ist unterwegs",
        "preheader_one": "Ihre Bestellung {order} ist unterwegs – jetzt Sendung verfolgen.",
        "preheader_many": "Ihre Bestellung {order} ist unterwegs – jetzt Sendungen verfolgen.",
        "eyebrow": "Versandbestätigung",
        "headline": "Ihre Bestellung ist unterwegs.",
        "greeting": "Guten Tag",
        "intro_one": "Ihre Bestellung <b>{order}</b> wird unser Lager heute verlassen. <br>"
                     "Sie können Ihre Sendung in Kürze über den folgenden Link verfolgen.",
        "intro_many": "Ihre Bestellung <b>{order}</b> wird unser Lager heute verlassen. <br>"
                      "Sie können Ihre Sendungen in Kürze über die folgenden Links verfolgen.",
        "track_label": "Sendung verfolgen",
        "questions": "Bei Fragen antworten Sie einfach auf diese E-Mail.",
        "closing": "Freundliche Grüsse",
        "footer_note": "Dies ist eine automatisch erstellte Versandmitteilung.",
        "post": "Schweizer Post",
    },
    "f": {
        "html_language": "fr",
        "subject": "Votre commande {order} est en route",
        "preheader_one": "Votre commande {order} est en route – suivez votre colis.",
        "preheader_many": "Votre commande {order} est en route – suivez vos colis.",
        "eyebrow": "Confirmation d’expédition",
        "headline": "Votre commande est en route.",
        "greeting": "Bonjour",
        "intro_one": "Votre commande <b>{order}</b> quittera notre entrepôt aujourd’hui. <br>"
                     "Vous pourrez bientôt suivre votre colis à l’aide du lien suivant.",
        "intro_many": "Votre commande <b>{order}</b> quittera notre entrepôt aujourd’hui. <br>"
                      "Vous pourrez bientôt suivre vos colis à l’aide des liens suivants.",
        "track_label": "Suivre le colis",
        "questions": "Pour toute question, il vous suffit de répondre à cet e-mail.",
        "closing": "Meilleures salutations",
        "footer_note": "Ceci est un avis d’expédition généré automatiquement.",
        "post": "La Poste Suisse",
    },
    "e": {
        "html_language": "en",
        "subject": "Your order {order} is on its way",
        "preheader_one": "Your order {order} is on its way – track your parcel now.",
        "preheader_many": "Your order {order} is on its way – track your parcels now.",
        "eyebrow": "Shipping confirmation",
        "headline": "Your order is on its way.",
        "greeting": "Hello",
        "intro_one": "Your order <b>{order}</b> will leave our warehouse today. <br>"
                     "You will shortly be able to track your parcel using the link below.",
        "intro_many": "Your order <b>{order}</b> will leave our warehouse today. <br>"
                      "You will shortly be able to track your parcels using the links below.",
        "track_label": "Track parcel",
        "questions": "If you have any questions, simply reply to this email.",
        "closing": "Kind regards",
        "footer_note": "This is an automatically generated shipping notification.",
        "post": "Swiss Post",
    },
}

_TAG = re.compile(r"<[^>]+>")


def display_number(number: str) -> str:
    """As printed on the label: Post 99.37.104242.10010235, DPD 0608 5106 2019 60."""
    carrier = detect_carrier(number)
    if carrier == Carrier.POST:
        return f"{number[:2]}.{number[2:4]}.{number[4:10]}.{number[10:]}"
    if carrier == Carrier.DPD:
        return " ".join(number[i:i + 4] for i in range(0, len(number), 4))
    return number


def _carrier_label(number: str, t: dict) -> str:
    # Only Post and DPD Classic get emails (skip_reason).
    return t["post"] if detect_carrier(number) == Carrier.POST else "DPD Classic"


@lru_cache(maxsize=1)
def _template():
    from jinja2 import Environment, FileSystemLoader, select_autoescape  # only needed when sending

    env = Environment(loader=FileSystemLoader(resource_path(TEMPLATE.parent)), autoescape=select_autoescape(["html"]))
    return env.get_template(TEMPLATE.name)


def render(language: str, order_number: str, numbers: list[str], note: str = "") -> tuple[str, str, str]:
    """(subject, plain text, HTML) in the customer's language. `note` goes on top (test mode, copies)."""
    from markupsafe import Markup

    t = _TEXTS.get(language, _TEXTS["d"])
    many = len(numbers) > 1
    intro = t["intro_many"] if many else t["intro_one"]
    parcels = [{"carrier": _carrier_label(n, t), "number": display_number(n), "url": tracking_url(n) or ""}
               for n in numbers]
    html_text = _template().render(
        html_language=t["html_language"],
        subject=t["subject"].format(order=order_number),
        preheader=(t["preheader_many"] if many else t["preheader_one"]).format(order=order_number),
        logo_url=LOGO_URL,
        test_note=note,
        eyebrow=t["eyebrow"],
        headline=t["headline"],
        greeting=t["greeting"],
        # The text's own tags (<b>, <br>) stay; the order number is escaped.
        introduction=Markup(intro).format(order=order_number),
        track_label=t["track_label"],
        parcels=parcels,
        questions=t["questions"],
        closing=t["closing"],
        footer_note=t["footer_note"],
    )
    plain_intro = _TAG.sub("", intro.replace("<br>", "\n")).format(order=order_number)
    text = "\n".join([*([note, ""] if note else []), t["greeting"], "", plain_intro, "",
                      *(f"{p['carrier']} {p['number']}: {p['url']}" for p in parcels), "",
                      t["questions"], "", t["closing"], COMPANY, "", t["footer_note"], ""])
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

    def send(self, message: EmailMessage) -> dict:
        c = self.config
        with smtplib.SMTP(c.smtp_server, c.smtp_port, local_hostname=c.smtp_local_hostname or None,
                          timeout=30) as smtp:
            if c.smtp_starttls:
                smtp.starttls()
            if c.smtp_user:
                smtp.login(c.smtp_user, c.smtp_password)
            # Raises if no recipient was accepted; returns the refused ones if only some were.
            return smtp.send_message(message)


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

    def request(self, order_number: str, tracking_number: str, actor: str, service_code: str = "",
                info: MailInfo | None = None) -> dict:
        """The phone asked for an email for this number. Returns its mail status. `info` from the order
        just read saves a database query (the language isn't needed for this check)."""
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
            if info is None:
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
            refused = self._sender.send(message) or {}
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
        # "Accepted" is all we can know: delivery happens later at the mail provider. To trace an email
        # there (e.g. Google Admin console, Email Log Search), search for the Message-ID.
        # Test addresses are our own, so they're logged; customer addresses only as a count.
        sent_to = message["To"] if self.test_mode else f"{len(to)} recipient(s)"
        log.info("%sMail for order %s (%s) accepted by the mail server for %s, Message-ID %s",
                 prefix, order_number, numbers, sent_to, message["Message-ID"])
        if refused:
            log.warning("Mail for order %s: the mail server refused %s", order_number, ", ".join(refused))
        self._on_event(f"{prefix}Tracking-Mail für Auftrag {order_number} gesendet ({numbers})")
        if not self.test_mode:
            self._send_copy(order_number, [r.tracking_number for r in to_send], info.language, to, refused)

    def _send_copy(self, order_number: str, numbers: list[str], language: str, to: list[str], refused: dict) -> None:
        copy_to = [a for a in _ADDRESS_SPLIT.split(self.config.mail_copy_to) if a]
        if not copy_to:
            return
        note = f"KOPIE zur Kontrolle – gesendet an: {', '.join(a for a in to if a not in refused)}"
        if refused:
            note += f" – vom Mailserver abgelehnt: {', '.join(refused)}"
        try:
            self._sender.send(self._build(order_number, numbers, language, copy_to, note, "[KOPIE] "))
        except Exception as exc:
            log.warning("Copy of the mail for order %s not sent: %s", order_number, exc)

    def _message(self, order_number: str, numbers: list[str], language: str, to: list[str]) -> EmailMessage | None:
        c = self.config
        note = ""
        if c.mail_test_mode:
            if not c.mail_test_recipient:
                log.warning("Mail test mode without mail_test_recipient: mail for order %s not sent", order_number)
                return None
            note = f"TESTMODUS – echte Empfänger: {', '.join(to)}"
            to = [c.mail_test_recipient]
        return self._build(order_number, numbers, language, to, note, "[TEST] " if note else "")

    def _build(self, order_number: str, numbers: list[str], language: str, to: list[str], note: str,
               prefix: str) -> EmailMessage:
        c = self.config
        subject, text, html_text = render(language, order_number, numbers, note)
        message = EmailMessage()
        message["Subject"] = prefix + subject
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
            at = dtime(18, 0)
        return send_time(now, at)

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
    return "Tracking-Mails: live" + (f" (Kopie an {config.mail_copy_to})" if config.mail_copy_to.strip() else "")
