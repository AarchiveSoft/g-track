"""Assign scanned tracking numbers to orders.

Tracking numbers live in one free-text cell (do_stamm.o3_versand_tracking_nr). Our own numbers are
appended as ", <number>". Existing content is hand-typed and very varied ("AB per eMail gesendet",
"99.37.104242.10008959", "993710424210007312 / 13", "0608 0071448937 L"), so it is never rewritten:
assigning only appends, and undo only removes exactly what was appended.

Every write is guarded: the order must exist and still have the value we just read, the new value
must fit the column, and exactly one row may change. In dry-run mode nothing is written; the
statement that would run is logged instead.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Mapping, Protocol

log = logging.getLogger(__name__)

SEPARATOR = ", "
# Entries in the cell are separated by commas, semicolons or slashes; spaces and dots can be part of
# a hand-typed number ("0608 5032 1450 06", "99.37.104242.10008959").
_ENTRY_SPLIT = re.compile(r"[,;/]+")
_NUMBER_NOISE = re.compile(r"[\s.]")


@dataclass(frozen=True)
class Order:
    order_number: str
    address_id: str
    first_name: str
    last_name: str
    zip_code: str
    # Invoice date, else delivery(-note) date, else posting date (see database._DOCUMENT_DATE).
    document_date: date | None
    shipping: str
    tracking: str  # raw cell value
    saved_by: str = ""
    # Stock locations of the order's items (art_proto.p2_lagerort), e.g. ("1", "2") for a mixed order.
    locations: tuple[str, ...] = ()
    # "invoice" (o1_status 'f') or "delivery_note" ('l').
    document_type: str = ""
    # For the customer email (gtrack/mail.py); never sent to the phone.
    delivery_email: str = ""
    customer_email: str = ""

    @property
    def tracking_numbers(self) -> list[str]:
        return extract_numbers(self.tracking)

    def to_json(self, location_names: Mapping[str, str] | None = None) -> dict:
        names = location_names or {}
        return {
            "locations": [names.get(loc, loc) for loc in self.locations],
            "orderNumber": self.order_number,
            "addressId": self.address_id,
            "firstName": self.first_name,
            "lastName": self.last_name,
            "zip": self.zip_code,
            "date": self.document_date.isoformat() if self.document_date else None,
            "documentType": self.document_type,
            "shipping": self.shipping,
            "trackingNumbers": self.tracking_numbers,
        }


class OrderRepository(Protocol):
    def recent_orders(self, since: date, user: str | None = None, location: str | None = None) -> list[Order]:
        """Orders invoiced since `since`: last saved by `user`, or with items in stock `location`."""

    def get_order(self, order_number: str) -> Order | None: ...

    def update_tracking(self, order_number: str, expected: str, new: str) -> int:
        """Write `new` only if the cell still equals `expected`; returns the number of changed rows."""

    def tracking_max_length(self) -> int | None: ...

    def tracking_cells(self, order_numbers: list[str]) -> dict[str, str]:
        """Raw tracking cell per order number (missing orders are left out)."""

    def recent_users(self, since: date) -> list[str]: ...

    def update_statement(self) -> str:
        """The SQL used by update_tracking, for dry-run output."""


class OrderError(Exception):
    """Expected problem with a request; the message is shown on the phone (German)."""

    status = 409


class OrderNotFound(OrderError):
    status = 404


class WrongOrder(OrderError):
    status = 409


class FieldFull(OrderError):
    status = 409


class ConcurrentChange(OrderError):
    status = 409


class OrderLocked(OrderError):
    """The order is open in the ERP, which locks its row until it's closed there."""

    status = 409


@dataclass
class AssignResult:
    status: str  # "ok", "already", "not_assigned", "dry_run"
    order_number: str
    tracking_numbers: list[str]
    dry_run: bool = False
    sql: str = ""
    params: list[str] = field(default_factory=list)
    # The order as read before writing: the mail and DELR checks use it instead of querying again,
    # so the phone gets its answer sooner. Not sent to the phone.
    order: Order | None = field(default=None, repr=False, compare=False)

    def to_json(self) -> dict:
        return {"status": self.status, "orderNumber": self.order_number,
                "trackingNumbers": self.tracking_numbers, "dryRun": self.dry_run}


def _compact(text: str) -> str:
    return _NUMBER_NOISE.sub("", text).upper()


def extract_numbers(cell: str | None) -> list[str]:
    """The tracking numbers in a cell, for display and counting. Notes like "AB gemailt" and
    shorthand suffixes like "/ 13" are left out (an entry needs 8+ characters with 6+ digits)."""
    numbers = []
    for entry in _ENTRY_SPLIT.split(cell or ""):
        compact = _compact(entry)
        if len(compact) >= 8 and sum(ch.isdigit() for ch in compact) >= 6:
            numbers.append(compact)
    return numbers


def contains_number(cell: str | None, number: str) -> bool:
    """True if the number is already in the cell, also when typed with dots or spaces."""
    return _compact(number) in _compact(cell or "")


def append_number(cell: str | None, number: str) -> str:
    """Existing content stays exactly as it is (only trailing blanks are trimmed)."""
    existing = (cell or "").rstrip()
    return f"{existing}{SEPARATOR}{number}" if existing else number


def remove_number(cell: str | None, number: str) -> str | None:
    """Removes the number as appended by append_number, with its separator. None if it isn't
    there as its own entry (e.g. typed by hand with dots): that content is left alone."""
    existing = (cell or "").rstrip()
    if existing == number:
        return ""
    pattern = re.compile(rf"(^|,\s*){re.escape(number)}(?=\s*(,|$))")
    match = pattern.search(existing)
    if match is None:
        return None
    if match.group(1):  # ", <number>" somewhere after the first entry
        result = existing[:match.start()] + existing[match.end():]
    else:  # "<number>, ..." at the start: drop the number and the following separator
        result = re.sub(r"^\s*,\s*", "", existing[match.end():])
    return result.strip()


class OrderService:
    def __init__(self, repository: OrderRepository, dry_run: bool, lookback_days: int,
                 max_length_override: int = 0) -> None:
        self.repository = repository
        self.dry_run = dry_run
        self.lookback_days = lookback_days
        self._max_length_override = max_length_override
        self._max_length: int | None = None
        self._max_length_loaded = False

    def recent_orders(self, user: str | None = None, location: str | None = None) -> list[Order]:
        if not user and not location:
            raise ValueError("user or location required")
        return self.repository.recent_orders(self._since(self.lookback_days), user=user, location=location)

    def recent_users(self, days: int = 180) -> list[str]:
        return self.repository.recent_users(self._since(days))

    def assign(self, order_number: str, tracking_number: str, address_id: str = "",
               actor: str = "") -> AssignResult:
        order = self._load(order_number, address_id)
        if contains_number(order.tracking, tracking_number):
            # The phone retried after a lost answer, or the number was already entered by hand.
            return AssignResult("already", order.order_number, order.tracking_numbers, order=order)
        new_value = append_number(order.tracking, tracking_number)
        return self._write(order, new_value, f"assign {tracking_number}", actor)

    def unassign(self, order_number: str, tracking_number: str, address_id: str = "",
                 actor: str = "") -> AssignResult:
        order = self._load(order_number, address_id)
        new_value = remove_number(order.tracking, tracking_number)
        if new_value is None:
            return AssignResult("not_assigned", order.order_number, order.tracking_numbers, order=order)
        return self._write(order, new_value, f"unassign {tracking_number}", actor)

    def check(self, items: list[tuple[str, str]]) -> dict[tuple[str, str], str]:
        """Is each (order number, tracking number) still in the ERP? → "present", "missing", or
        "unknown" (order not found). One query for all orders."""
        cells = self.repository.tracking_cells([order for order, _ in items])
        result = {}
        for order, number in items:
            if order not in cells:
                result[(order, number)] = "unknown"
            else:
                result[(order, number)] = "present" if contains_number(cells[order], number) else "missing"
        return result

    def max_length(self) -> int | None:
        if self._max_length_override:
            return self._max_length_override
        if not self._max_length_loaded:
            try:
                self._max_length = self.repository.tracking_max_length()
            except Exception as exc:  # metadata lookup is a nice-to-have
                log.warning("Could not read tracking column width: %s", exc)
            self._max_length_loaded = True
        return self._max_length

    # --- internals --------------------------------------------------------------------------

    def _load(self, order_number: str, address_id: str) -> Order:
        order = self.repository.get_order(order_number)
        if order is None:
            raise OrderNotFound(f"Auftrag {order_number} nicht gefunden")
        # Second key from the phone's list: protects against writing to a mistyped/other order.
        if address_id and str(order.address_id) != str(address_id):
            raise WrongOrder(f"Auftrag {order_number} gehört zu einem anderen Kunden")
        return order

    def _write(self, order: Order, new_value: str, action: str, actor: str) -> AssignResult:
        # The guard compares with the cell exactly as read (including trailing blanks).
        old_value = order.tracking or ""
        new_numbers = extract_numbers(new_value)
        limit = self.max_length()
        if limit and len(new_value) > limit:
            raise FieldFull(f"Feld voll: {len(new_value)} von max. {limit} Zeichen")

        params = [new_value, order.order_number, old_value]
        if self.dry_run:
            sql = self.repository.update_statement()
            message = (f"DRY RUN ({action}, by {actor or '?'}) - nothing written:\n"
                       f"  {' '.join(sql.split())}\n"
                       f"  params: {params}\n"
                       f"  cell: {old_value!r} -> {new_value!r}")
            # Goes to the console and to gtrack.log.
            log.warning("%s", message)
            return AssignResult("dry_run", order.order_number, new_numbers, dry_run=True, sql=sql, params=params,
                                order=order)

        changed = self.repository.update_tracking(order.order_number, old_value, new_value)
        if changed != 1:
            raise ConcurrentChange("Auftrag wurde zwischenzeitlich geändert, bitte erneut versuchen")
        log.info("%s on order %s by %s: %r -> %r", action, order.order_number, actor or "?", old_value, new_value)
        return AssignResult("ok", order.order_number, new_numbers, order=order)

    @staticmethod
    def _since(days: int) -> date:
        return date.today() - timedelta(days=days)
