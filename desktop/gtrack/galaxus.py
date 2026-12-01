"""Galaxus parcels: one tracking number for several Galaxus orders packed together.

Orders for Galaxus often go out together (e.g. a backorder article for many orders arrives). The
delivery notes of the parcel lie on the packing table; the person scans the parcel label and types
(or later scans) each order number. Every number is checked against the ERP as it is entered, and
everything is checked again just before writing:

- the order exists and is a delivery note or invoice,
- it belongs to Digitec Galaxus AG (galaxus_customer_ids) and has a Galaxus order ID in o1_referenz
  (service/RMA cases like "SVC8318302" are assigned the normal way, they get no dispatch notice),
- it has no other tracking number yet (Galaxus: one dispatch notice per order and parcel),
- it isn't in the list twice,
- all orders go to the same delivery address (one parcel can't go to two warehouses).

Assigning is all or nothing: if a write fails halfway (e.g. an order is open in the ERP), the numbers
already written are removed again. Each order then gets its own dispatch notice (gtrack/delr.py) with
the shared tracking number as SHIPMENT_ID.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Protocol

from .delr import DelrInfo, DelrQueue, galaxus_order_id, parcel_numbers
from .orders import AssignResult, Order, OrderError, OrderService, contains_number

log = logging.getLogger(__name__)

MAX_PARCEL_ORDERS = 60


class GalaxusRepository(Protocol):
    def delr_info(self, order_number: str) -> DelrInfo | None: ...


@dataclass
class ParcelOrder:
    """One entered order number and what the check found. message = German text for the phone."""

    order_number: str
    ok: bool = False
    message: str = ""
    # "already": this tracking number is in the order already (counts as fine, nothing to write).
    status: str = ""
    order: Order | None = None
    info: DelrInfo | None = None

    def to_json(self) -> dict:
        data: dict = {"orderNumber": self.order_number, "ok": self.ok, "message": self.message or None,
                      "status": self.status or None}
        if self.order and self.info:
            a = self.info.address
            data.update(addressId=self.order.address_id, galaxusOrderId=galaxus_order_id(self.info.reference),
                        name=a.name, street=a.street, zip=a.zip_code, city=a.city,
                        date=self.order.document_date.isoformat() if self.order.document_date else None,
                        documentType=self.order.document_type, items=len(self.info.items))
        return data


@dataclass
class ParcelResult:
    status: str  # "ok", "dry_run", "invalid"
    orders: list[ParcelOrder] = field(default_factory=list)
    message: str = ""
    dry_run: bool = False

    def to_json(self) -> dict:
        return {"status": self.status, "dryRun": self.dry_run, "message": self.message or None,
                "orders": [o.to_json() for o in self.orders]}


class ParcelError(OrderError):
    """A write failed; the ones already written were removed again."""

    status = 409


def _destination(info: DelrInfo) -> tuple[str, str]:
    return (info.address.zip_code.strip(), " ".join(info.address.street.casefold().split()))


class GalaxusParcels:
    def __init__(self, orders: OrderService, repository: GalaxusRepository, customer_ids: list[str],
                 delr: DelrQueue | None = None) -> None:
        self.orders = orders
        self.repository = repository
        self._customer_ids = customer_ids  # the config's list: edits apply at once
        self.delr = delr

    def check(self, order_numbers: list[str], tracking_number: str) -> list[ParcelOrder]:
        """Checks every entered order; the first valid order's address is the parcel's destination."""
        results: list[ParcelOrder] = []
        seen: set[str] = set()
        destination: tuple[str, str] | None = None
        destination_label = ""
        for raw in order_numbers[:MAX_PARCEL_ORDERS]:
            number = str(raw).strip()
            entry = ParcelOrder(number)
            results.append(entry)
            if not number.isdigit():
                entry.message = "Ungültige Auftragsnummer"
                continue
            if number in seen:
                entry.message = "Doppelt erfasst"
                continue
            seen.add(number)
            self._check_one(entry, tracking_number)
            if not entry.ok or entry.info is None:
                continue
            here = _destination(entry.info)
            if destination is None:
                destination = here
                destination_label = f"{entry.info.address.zip_code} {entry.info.address.city}".strip()
            elif here != destination:
                a = entry.info.address
                entry.ok = False
                entry.message = (f"Geht an {a.street}, {a.zip_code} {a.city} – die anderen Aufträge an "
                                 f"{destination_label}. Ein Paket hat nur eine Lieferadresse.")
        return results

    def assign(self, order_numbers: list[str], tracking_number: str, actor: str) -> ParcelResult:
        checked = self.check(order_numbers, tracking_number)
        if not checked:
            return ParcelResult("invalid", checked, "Keine Aufträge erfasst")
        if len(order_numbers) > MAX_PARCEL_ORDERS:
            return ParcelResult("invalid", checked, f"Höchstens {MAX_PARCEL_ORDERS} Aufträge pro Paket")
        if not all(entry.ok for entry in checked):
            return ParcelResult("invalid", checked, "Nicht alle Aufträge sind gültig")

        written: list[ParcelOrder] = []
        dry_run = False
        for entry in checked:
            if entry.status == "already":
                continue
            try:
                result: AssignResult = self.orders.assign(entry.order_number, tracking_number,
                                                          entry.order.address_id if entry.order else "", actor)
            except Exception as exc:
                undone, stuck = self._roll_back(written, tracking_number, actor)
                reason = str(exc) if isinstance(exc, OrderError) else "Datenbank nicht erreichbar"
                if not isinstance(exc, OrderError):
                    log.exception("Galaxus parcel %s: writing order %s failed", tracking_number, entry.order_number)
                note = ""
                if stuck:
                    note = (f" ACHTUNG: In {', '.join(stuck)} steht die Nummer noch – bitte im ERP entfernen.")
                elif undone:
                    note = " Bereits geschriebene Aufträge wurden zurückgenommen."
                raise ParcelError(f"Auftrag {entry.order_number}: {reason.rstrip('.')}.{note}") from exc
            dry_run = dry_run or result.dry_run
            entry.status = result.status
            written.append(entry)

        if self.delr:
            for entry in checked:
                if entry.status in ("ok", "already") or (entry.status == "dry_run" and self.delr.target == "local"):
                    self.delr.request(entry.order_number, tracking_number, actor)
        numbers = ", ".join(e.order_number for e in checked)
        log.info("Galaxus parcel %s -> orders %s by %s%s", tracking_number, numbers, actor or "?",
                 " (test mode, nothing written)" if dry_run else "")
        return ParcelResult("dry_run" if dry_run else "ok", checked, dry_run=dry_run)

    # --- internals ---------------------------------------------------------------------------

    def _check_one(self, entry: ParcelOrder, tracking_number: str) -> None:
        number = entry.order_number
        try:
            order = self.orders.repository.get_order(number)
            info = self.repository.delr_info(number) if order else None
        except OrderError as exc:  # e.g. open in the ERP
            entry.message = str(exc)
            return
        except Exception:
            log.exception("Galaxus parcel check of order %s failed", number)
            entry.message = "Datenbank nicht erreichbar"
            return
        if order is None or info is None:
            entry.message = f"Auftrag {number} nicht gefunden"
            return
        entry.order, entry.info = order, info
        if order.address_id not in {str(c).strip() for c in self._customer_ids}:
            name = f"{order.first_name} {order.last_name}".strip()
            entry.message = f"Kein Galaxus-Auftrag ({name or 'anderer Kunde'})"
            return
        if not order.document_type:
            entry.message = "Weder Lieferschein noch Rechnung"
            return
        if not galaxus_order_id(info.reference):
            entry.message = (f"Servicefall/keine Galaxus-Bestellnummer (Referenz „{info.reference or '–'}“) – "
                             f"bitte einzeln zuordnen")
            return
        if contains_number(order.tracking, tracking_number):
            entry.ok, entry.status = True, "already"
            return
        others = [n for n in parcel_numbers(order.tracking) if n != tracking_number]
        if others:
            entry.message = f"Hat schon die Sendungsnummer {others[0]}"
            return
        entry.ok = True

    def _roll_back(self, written: list[ParcelOrder], tracking_number: str, actor: str) -> tuple[bool, list[str]]:
        """Removes the number from the orders written so far. Returns (any written, orders it stayed in)."""
        undone, stuck = False, []
        for entry in written:
            if entry.status != "ok":  # dry run: nothing was written
                continue
            undone = True
            try:
                self.orders.unassign(entry.order_number, tracking_number,
                                     entry.order.address_id if entry.order else "", f"{actor} (Rückgängig)")
            except Exception:
                log.exception("Galaxus parcel %s: rolling back order %s failed – remove it by hand",
                              tracking_number, entry.order_number)
                stuck.append(entry.order_number)
        return undone, stuck
