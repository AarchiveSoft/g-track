"""Request handling for the phone API and the pairing web page, independent of HTTP and Qt.

Endpoints (all except the web page need the header X-Auth-Token):
    GET  /ping                         connection test
    POST /scan                         log a scan (CSV + clipboard), unchanged from the first version
    GET  /orders[?location=&q=]        recent orders for the token's person, or a stock location's
                                       (location tokens: always their own; PC token: ?user= or ?location=)
         [&trackingNumber=&serviceCode=]  with emails on: each order says whether that number would
                                       get a customer email ("mail": {"possible", "reason"})
    POST /assign                       {"orderNumber", "trackingNumber", "addressId"?, "notify"?, "serviceCode"?}
                                       notify: queue the customer email with the tracking link (gtrack/mail.py)
    POST /unassign                     same body; removes the number again (undo), cancels a pending email
    POST /check                        {"items": [{"orderNumber", "trackingNumber"}]} → still in the ERP?
                                       Each result also carries the number's email status ("mail").
    POST /mail/cancel                  {"orderNumber", "trackingNumber"} → stop a pending email
    POST /galaxus/check                {"trackingNumber", "orderNumbers": [...]} → each order checked for a
                                       Galaxus parcel (gtrack/galaxus.py); only people with Galaxus access
    POST /galaxus/assign               same body; writes the number into all orders (all or nothing)
    /ping and /orders also say "galaxus": "always", "optional" or "" for the token's person.
    GET  /users                        people and locations for a selection list
    GET  /  and  /pair?user= | ?location=   internal pairing page (no token; company network only)
    GET  /storno?t=<token>[&a=ja|nein]   answer page for a Galaxus cancellation, linked in its email
    POST /storno                       form: t, a0, g0, a1, g1, … (ja/nein and reason per article) → sends
                                       the answer (gtrack/canp.py). The token in the link is the permission; company network only

A3 robot (gtrack/a3entry.py), with its own token (a3_robot_token), only while the A3 entry is on:
    GET  /robot/job                    → {"job": {...} | null, "pollSeconds"}: the next order to type
    POST /robot/result                 {"id", "ok", "message"}: typed and saved, or why not
"""

from __future__ import annotations

import hmac
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Callable, Protocol
from urllib.parse import parse_qsl

from .carriers import CARRIERS, detect_carrier
from .config import Config
from .a3entry import ROBOT_POLL_S, EntryQueue
from .canp import CancelAlerts
from .delr import DelrQueue
from .galaxus import GalaxusParcels
from .mail import NO_MAIL, MailInfo, MailQueue
from .orders import OrderError, OrderService
from .pairing import computer_name, pairing_uri
from .store import TRACKING_NUMBER, InvalidScan, Scan, ScanStore, StoreUnavailable, scan_from_payload
from .users import User, UserDirectory
from .watchdog import AssignmentWatchdog
from . import web

log = logging.getLogger(__name__)

ORDER_NUMBER = re.compile(r"^[A-Za-z0-9-]{1,32}$")
# DPD service code from the label barcode (3 digits/letters), e.g. "101".
SERVICE_CODE = re.compile(r"^[0-9A-Z]{3}$")
MAX_ORDERS = 200
MAX_CHECK_ITEMS = 100


class ApiEvents(Protocol):
    def scan_received(self, scan: Scan, client: str) -> None: ...

    def pinged(self, client: str) -> None: ...

    def order_changed(self, text: str) -> None: ...

    def assignment_lost(self, text: str) -> None:
        """A number the app wrote has disappeared from its order (overwritten in the ERP)."""


@dataclass
class Response:
    status: int
    body: Any  # dict -> JSON, str -> HTML

    @property
    def is_html(self) -> bool:
        return isinstance(self.body, str)


@dataclass(frozen=True)
class Principal:
    """Who is calling: a person, a stock location (shared phone), or neither (the PC token)."""

    user: str | None = None
    location: str | None = None


def _error(status: int, message: str) -> Response:
    return Response(status, {"status": "error", "message": message})


class Api:
    def __init__(self, config: Config, store: ScanStore, orders: OrderService, users: UserDirectory,
                 events: ApiEvents, default_host: Callable[[], str],
                 watchdog: AssignmentWatchdog | None = None, mail: MailQueue | None = None,
                 delr: DelrQueue | None = None, galaxus: GalaxusParcels | None = None,
                 entry: EntryQueue | None = None, cancels: CancelAlerts | None = None) -> None:
        self.config = config
        self.store = store
        self.orders = orders
        self.users = users
        self.events = events
        self.default_host = default_host
        self.watchdog = watchdog
        self.mail = mail
        self.delr = delr
        self.galaxus = galaxus
        self.entry = entry
        self.cancels = cancels

    # --- entry point ------------------------------------------------------------------------

    def handle(self, method: str, path: str, query: dict[str, str], token: str, body: bytes | None,
               client: str, host_header: str) -> Response:
        if method == "GET" and path in ("/", "/pair"):
            if not self.config.web_page:
                return _error(404, "Unknown endpoint")
            return self._web(path, query, host_header)

        if path == "/storno" and self.cancels is not None:
            return self._cancellation(method, query, body, client)

        if path.startswith("/robot/"):
            return self._robot(method, path, token, body, client)

        principal = self.authenticate(token)
        if principal is None:
            log.info("Rejected request from %s: wrong token", client)
            return _error(401, "Invalid token")

        routes: dict[tuple[str, str], Callable[[], Response]] = {
            ("GET", "/ping"): lambda: self.ping(principal, client),
            ("GET", "/orders"): lambda: self.list_orders(principal, query),
            ("GET", "/users"): self.list_users,
            ("POST", "/scan"): lambda: self.scan(body, client),
            ("POST", "/assign"): lambda: self.change_order(principal, body, assign=True),
            ("POST", "/unassign"): lambda: self.change_order(principal, body, assign=False),
            ("POST", "/check"): lambda: self.check(body),
            ("POST", "/mail/cancel"): lambda: self.cancel_mail(body),
            ("POST", "/galaxus/check"): lambda: self.galaxus_parcel(principal, body, assign=False),
            ("POST", "/galaxus/assign"): lambda: self.galaxus_parcel(principal, body, assign=True),
        }
        route = routes.get((method, path))
        return route() if route else _error(404, "Unknown endpoint")

    def _cancellation(self, method: str, query: dict[str, str], body: bytes | None, client: str) -> Response:
        if method == "POST":
            query = dict(parse_qsl((body or b"").decode("utf-8", "replace")))
        token = query.get("t", "")
        view = self.cancels.view(token)
        if view is None:
            log.info("Unknown cancellation link from %s", client)
            return Response(404, web.render_cancel_unknown())
        if method != "POST" or view.record.answer:
            preset = query.get("a", "")
            reason = "Bereits versendet" if view.shipped else ""
            return Response(200, web.render_cancel(view, [preset] * len(view.rows), [""] * len(view.rows),
                                                   reason=reason))
        choices = [query.get(f"a{i}", "") for i in range(len(view.rows))]
        # One reason for all rejected articles; an article may have its own instead.
        shared = query.get("g", "")
        reasons = [query.get(f"g{i}", "") for i in range(len(view.rows))]
        if any(c not in ("ja", "nein") for c in choices):
            error = "Bitte jeden Artikel annehmen oder ablehnen."
        else:
            log.info("Cancellation %s answered from %s: %s", view.record.order_id, client, choices)
            error = self.cancels.answer(token, [None if c == "ja" else r if r.strip() else shared
                                                for c, r in zip(choices, reasons)])
        return Response(400 if error else 200, web.render_cancel(view, choices, reasons, error, shared))

    def _robot(self, method: str, path: str, token: str, body: bytes | None, client: str) -> Response:
        secret = self.config.a3_robot_token
        if not (self.entry and self.config.a3_entry_enabled and secret and token
                and hmac.compare_digest(token.encode(), secret.encode())):
            log.info("Rejected robot request from %s", client)
            return _error(401, "Invalid token")
        if (method, path) == ("GET", "/robot/job"):
            return Response(200, {"status": "ok", "job": self.entry.take(), "pollSeconds": ROBOT_POLL_S})
        if (method, path) == ("POST", "/robot/result"):
            try:
                payload = _json(body)
            except InvalidScan as exc:
                return _error(400, str(exc))
            job_id = str(payload.get("id") or "")
            if not self.entry.report(job_id, bool(payload.get("ok")), str(payload.get("message") or "")):
                return _error(409, "Unknown or finished job")
            return Response(200, {"status": "ok"})
        return _error(404, "Unknown endpoint")

    def authenticate(self, token: str) -> Principal | None:
        if token and hmac.compare_digest(token.encode(), self.config.token.encode()):
            return Principal()
        user = self.users.user_for_token(token)
        if user:
            return Principal(user=user)
        location = self.users.location_for_token(token)
        return Principal(location=location) if location else None

    # --- phone API --------------------------------------------------------------------------

    def ping(self, principal: Principal, client: str) -> Response:
        self.events.pinged(client)
        payload: dict[str, Any] = {"status": "ok", "dryRun": self.orders.dry_run, "mail": self._mail_state()}
        if principal.user:
            payload.update(user=principal.user, userName=self.users.display_name(principal.user))
        if principal.location:
            payload.update(location=principal.location, locationName=self.users.location_name(principal.location))
        payload["galaxus"] = self._galaxus_access(principal)
        return Response(200, payload)

    def scan(self, body: bytes | None, client: str) -> Response:
        try:
            scan = scan_from_payload(_json(body))
            stored = self.store.add(scan)
        except InvalidScan as exc:
            return _error(400, str(exc))
        except StoreUnavailable as exc:
            log.warning("%s", exc)
            return _error(503, str(exc))
        if not stored:
            log.info("Duplicate delivery of %s ignored", scan.tracking_number)
            return Response(200, {"status": "duplicate"})
        log.info("Received %s from %s (%s)", scan.tracking_number, scan.device, client)
        self.events.scan_received(scan, client)
        return Response(200, {"status": "ok"})

    def list_orders(self, principal: Principal, query: dict[str, str]) -> Response:
        # A location token is fixed to its location. A personal token lists the person's orders, or a
        # location's with ?location= (orders saved for a colleague); the person stays the logged actor.
        # The PC token may choose either.
        location = principal.location or query.get("location", "").strip() or None
        user = None if location else (principal.user or query.get("user", "").strip())
        if location and location not in self.config.locations:
            return _error(400, f"Unbekannter Lagerort {location}")
        if not user and not location:
            return _error(400, "Kein Benutzer angegeben")
        try:
            orders = self.orders.recent_orders(user=user or None, location=location or None)
        except Exception:
            log.exception("Loading orders for %s failed", user or f"location {location}")
            return _error(503, "Datenbank nicht erreichbar")

        search = query.get("q", "").strip().casefold()
        if search:
            orders = [o for o in orders if search in " ".join(
                (o.order_number, o.first_name, o.last_name, o.zip_code)).casefold()]
        names = self.users.location_names()
        number = query.get("trackingNumber", "").strip()
        service_code = query.get("serviceCode", "").strip().upper()
        preview = bool(self.mail and self.mail.enabled and TRACKING_NUMBER.match(number))
        if not SERVICE_CODE.match(service_code):
            service_code = ""
        listed = []
        for o in orders[:MAX_ORDERS]:
            item = o.to_json(names)
            if preview:
                info = MailInfo(o.delivery_email, o.customer_email, "", o.shipping)
                item["mail"] = self.mail.preview(number, info, service_code)
            listed.append(item)
        payload: dict[str, Any] = {"status": "ok", "dryRun": self.orders.dry_run, "mail": self._mail_state(),
                                   "galaxus": self._galaxus_access(principal), "orders": listed}
        if location:
            payload.update(location=location, locationName=self.users.location_name(location))
        else:
            payload.update(user=user, userName=self.users.display_name(user))
        if not principal.location:
            # What a personal phone can switch to (the chips on the order screen): only the person's
            # home location if one is set in "Benutzer verwalten", otherwise every location.
            home = self.users.home_location(principal.user) if principal.user else ""
            options = [loc for loc in self.users.locations() if not home or loc.id == home]
            payload["availableLocations"] = [{"id": loc.id, "name": loc.name} for loc in options]
        return Response(200, payload)

    def change_order(self, principal: Principal, body: bytes | None, assign: bool) -> Response:
        try:
            payload = _json(body)
        except InvalidScan as exc:
            return _error(400, str(exc))
        order_number = str(payload.get("orderNumber") or "")
        number = str(payload.get("trackingNumber") or "")
        address_id = str(payload.get("addressId") or "")
        notify = payload.get("notify") is True
        service_code = str(payload.get("serviceCode") or "").upper()
        if not ORDER_NUMBER.match(order_number) or not TRACKING_NUMBER.match(number):
            return _error(400, "Ungültige Auftrags- oder Sendungsnummer")
        if not SERVICE_CODE.match(service_code):
            service_code = ""

        actor = self._actor(principal)
        try:
            if assign:
                result = self.orders.assign(order_number, number, address_id, actor)
            else:
                result = self.orders.unassign(order_number, number, address_id, actor)
        except OrderError as exc:
            return _error(exc.status, str(exc))
        except Exception:
            log.exception("Changing order %s failed", order_number)
            return _error(503, "Datenbank nicht erreichbar")

        if self.watchdog and result.status == "ok":
            # Re-read it a few times: an order open in the ERP would overwrite it on save.
            if assign:
                self.watchdog.watch(order_number, number, actor)
            else:
                self.watchdog.cancel(order_number, number)

        verb = "zugeordnet" if assign else "entfernt"
        prefix = "[Testmodus] " if result.dry_run else ""
        if result.status in ("ok", "dry_run"):
            carrier = CARRIERS.get(detect_carrier(number))
            label = f"{carrier.name} " if carrier else ""
            self.events.order_changed(f"{prefix}{label}{number} → Auftrag {order_number} {verb} ({actor})")

        if self.delr:
            if not assign:
                self.delr.cancel(order_number, number)
            # Like the emails: with the database in test mode only a local DELR (files only) makes sense.
            elif result.status in ("ok", "already") or (result.dry_run and self.delr.target == "local"):
                self.delr.request(order_number, number, actor,
                                  customer_id=str(result.order.address_id) if result.order else None)

        mail = dict(NO_MAIL)
        if self.mail:
            if not assign:
                mail = self.mail.cancel(order_number, number)
            # In the database test mode nothing was written: only a mail test makes sense then.
            elif notify and (result.status in ("ok", "already") or (result.dry_run and self.mail.test_mode)):
                order = result.order
                info = MailInfo(order.delivery_email, order.customer_email, "", order.shipping) if order else None
                mail = self.mail.request(order_number, number, actor, service_code, info=info)
            else:
                mail = self.mail.status(order_number, number)
        return Response(200, {**result.to_json(), "mail": mail})

    def check(self, body: bytes | None) -> Response:
        """Are these numbers still in their orders? The phone asks when History is opened."""
        try:
            items = _json(body).get("items") or []
        except InvalidScan as exc:
            return _error(400, str(exc))
        pairs = []
        for item in items[:MAX_CHECK_ITEMS] if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            order_number = str(item.get("orderNumber") or "")
            number = str(item.get("trackingNumber") or "")
            if ORDER_NUMBER.match(order_number) and TRACKING_NUMBER.match(number):
                pairs.append((order_number, number))
        try:
            status = self.orders.check(pairs)
        except Exception:
            log.exception("Checking %d assignments failed", len(pairs))
            return _error(503, "Datenbank nicht erreichbar")
        return Response(200, {"status": "ok", "results": [
            {"orderNumber": o, "trackingNumber": n, "status": status[(o, n)],
             "mail": self.mail.status(o, n) if self.mail else dict(NO_MAIL)} for o, n in pairs]})

    def cancel_mail(self, body: bytes | None) -> Response:
        """Stop a pending customer email (History on the phone)."""
        try:
            payload = _json(body)
        except InvalidScan as exc:
            return _error(400, str(exc))
        order_number = str(payload.get("orderNumber") or "")
        number = str(payload.get("trackingNumber") or "")
        if not ORDER_NUMBER.match(order_number) or not TRACKING_NUMBER.match(number):
            return _error(400, "Ungültige Auftrags- oder Sendungsnummer")
        mail = self.mail.cancel(order_number, number) if self.mail else dict(NO_MAIL)
        if mail["status"] == "sent":
            return _error(409, "Die Tracking-Mail wurde bereits gesendet")
        return Response(200, {"status": "ok", "mail": mail})

    def galaxus_parcel(self, principal: Principal, body: bytes | None, assign: bool) -> Response:
        """Check (as the numbers are typed) or assign a Galaxus parcel: one number, several orders."""
        if not self.galaxus or not self._galaxus_access(principal):
            return _error(403, "Galaxus-Pakete sind für diesen Benutzer nicht freigeschaltet")
        try:
            payload = _json(body)
        except InvalidScan as exc:
            return _error(400, str(exc))
        number = str(payload.get("trackingNumber") or "")
        order_numbers = payload.get("orderNumbers")
        if not TRACKING_NUMBER.match(number) or not isinstance(order_numbers, list):
            return _error(400, "Ungültige Sendungsnummer oder Auftragsliste")
        order_numbers = [str(n) for n in order_numbers]
        if not assign:
            return Response(200, {"status": "ok", "dryRun": self.orders.dry_run,
                                  "orders": [o.to_json() for o in self.galaxus.check(order_numbers, number)]})

        actor = self._actor(principal)
        try:
            result = self.galaxus.assign(order_numbers, number, actor)
        except OrderError as exc:
            return _error(exc.status, str(exc))
        except Exception:
            log.exception("Galaxus parcel %s failed", number)
            return _error(503, "Datenbank nicht erreichbar")
        if result.status == "invalid":
            return Response(409, {**result.to_json(), "status": "error", "message": result.message})
        if self.watchdog:
            for entry in result.orders:
                if entry.status == "ok":
                    self.watchdog.watch(entry.order_number, number, actor)
        prefix = "[Testmodus] " if result.dry_run else ""
        self.events.order_changed(f"{prefix}Galaxus-Paket {number} → {len(result.orders)} Aufträge "
                                  f"({', '.join(o.order_number for o in result.orders)}) zugeordnet ({actor})")
        return Response(200, result.to_json())

    def _galaxus_access(self, principal: Principal) -> str:
        """Set per person and per location (shared phone); the PC token (tests, tools) always may."""
        if principal.location:
            return self.users.location_galaxus_access(principal.location)
        if not principal.user:
            return "always"
        return self.users.galaxus_access(principal.user)

    def _mail_state(self) -> dict:
        return self.mail.state() if self.mail else {"enabled": False, "testMode": False}

    def list_users(self) -> Response:
        return Response(200, {
            "status": "ok",
            "users": [{"login": u.login, "name": u.name} for u in self._all_users()],
            "locations": [{"id": loc.id, "name": loc.name} for loc in self.users.locations()],
        })

    def _actor(self, principal: Principal) -> str:
        if principal.user:
            return principal.user
        if principal.location:
            return f"Gerät {self.users.location_name(principal.location)}"
        return "PC-Token"

    # --- web page ---------------------------------------------------------------------------

    def _web(self, path: str, query: dict[str, str], host_header: str) -> Response:
        if path == "/":
            return Response(200, web.render_index(self.users.locations(), self._all_users()))

        host = self._phone_host(host_header)
        # The index form sends "who=user:<login>" or "who=location:<id>"; direct links may use either key.
        kind, _, key = query.get("who", "").partition(":")
        login = query.get("user", "").strip() or (key if kind == "user" else "")
        location = query.get("location", "").strip() or (key if kind == "location" else "")

        if location:
            if location not in self.config.locations:
                return Response(404, web.render_message("Unbekannt", "Diesen Standort gibt es nicht."))
            name = self.users.location_name(location)
            token = self.users.token_for_location(location)
            uri = pairing_uri(host, self.config.port, token, computer_name(), location=location, location_name=name)
            return Response(200, web.render_pair(name, "Gemeinsames Gerät", uri, host, self.config.port, token))

        users = {u.login: u for u in self._all_users()}
        user = users.get(login)
        if user is None:
            return Response(404, web.render_message("Unbekannt", "Diesen Benutzer gibt es nicht."))
        token = self.users.token_for(login)
        uri = pairing_uri(host, self.config.port, token, computer_name(), user.login, user.name)
        return Response(200, web.render_pair(user.name, user.login, uri, host, self.config.port, token))

    def _phone_host(self, host_header: str) -> str:
        """The name the phone should use: the configured server_name if set; otherwise the one the
        browser used (e.g. the internal subdomain), unless the phone can't resolve it. That's
        "localhost" (the phone itself) and bare Windows computer names like "SERVER01" (Android
        doesn't resolve those); then the PC's IP."""
        if self.config.server_name:
            return self.config.server_name
        host = host_header.rsplit(":", 1)[0].strip("[]") if host_header else ""
        if not host or "." not in host or host.startswith("127."):
            return self.default_host()
        return host

    def _all_users(self) -> list[User]:
        """People offered for pairing (hidden ones, e.g. shared PC logins, left out)."""
        return self.users.users(self.recent_logins())

    def recent_logins(self) -> list[str]:
        try:
            return self.orders.recent_users()
        except Exception as exc:
            log.warning("Could not load users from the database: %s", exc)
            return []


def _json(body: bytes | None) -> dict:
    try:
        payload = json.loads((body or b"").decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise InvalidScan("Invalid JSON") from None
    if not isinstance(payload, dict):
        raise InvalidScan("Body must be a JSON object")
    return payload
