"""Galaxus Partner Integration Test (PIT): answer Galaxus's test orders without A3.

Galaxus's test orders don't exist in A3 (and two of them are direct deliveries, which we never do),
so their dispatch notice and invoice can't come from A3 like the real ones. This tool builds them
straight from the received test order, with the same document builders as the real flow, and only
ever talks to Galaxus's *test* folders.

Run from the desktop folder, with the SFTP login and galaxus_supplier_id in config.json:

    .venv\\Scripts\\python -m gtrack.pit fetch            pick up the test orders and confirm them (ORDR)
    .venv\\Scripts\\python -m gtrack.pit list             the test orders received so far
    .venv\\Scripts\\python -m gtrack.pit respond 12345    dispatch notice (DELR) + invoice (INVO)
    .venv\\Scripts\\python -m gtrack.pit respond 12345 --only delr   (or invo, or ordr: a corrected confirmation)
    .venv\\Scripts\\python -m gtrack.pit respond 12345 --less K6365=2   without 2 cancelled pieces of K6365

--dry-run writes the files to galaxus/ only (nothing is fetched, removed or uploaded).
Galaxus checks every uploaded file and mails the result.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from . import edi
from .config import Config, config_file, load_config
from .delr import DelrAddress, DelrInfo, DelrItem, gtin14
from .delr import build_xml as build_delr
from .delr import file_name as delr_file_name
from .invo import InvoInfo, InvoItem
from .invo import build_xml as build_invo
from .invo import file_name as invo_file_name
from .ordp import GalaxusOrder, OrderInbox, SftpInbox, archived_order, build_ordr, check_ordr, ordr_file_name

VAT_RATE = Decimal("8.1")
CENT = Decimal("0.01")


def document_number(order: GalaxusOrder) -> str:
    """Our 'delivery note' and 'invoice' number for a test order (unique, never an A3 number)."""
    return f"PIT{order.order_id}"


def dummy_tracking(order: GalaxusOrder) -> str:
    """A Swiss Post shaped number per order (direct deliveries need a SHIPMENT_ID)."""
    return "9937" + "".join(c for c in order.order_id if c.isdigit())[-14:].zfill(14)


def without_cancelled(order: GalaxusOrder, less: list[str]) -> GalaxusOrder:
    """The order without the cancelled pieces ("ARTICLE=PIECES" each); raises ValueError if they don't fit."""
    for entry in less:
        article, _, number = entry.rpartition("=")
        line = next((i for i in order.items if i.supplier_pid == article), None)
        if line is None or not number.isdigit() or not 0 < int(number) <= line.quantity:
            raise ValueError(f"--less {entry}: not in the order like this ("
                             + ", ".join(f"{i.supplier_pid}={i.quantity:f}" for i in order.items) + ")")
        order = replace(order, items=tuple(replace(i, quantity=i.quantity - int(number)) if i is line else i
                                           for i in order.items if i is not line or i.quantity > int(number)))
    return order


def _address(order: GalaxusOrder) -> DelrAddress:
    a = order.delivery
    return DelrAddress(name=a.name, name2=a.name2 or a.department, street=a.street, zip_code=a.zip_code, city=a.city,
                       country_code=a.country_code or "CH")


def problems(order: GalaxusOrder) -> list[str]:
    found = []
    if not order.items:
        found.append("no items")
    for item in order.items:
        if not gtin14(item.gtin):
            found.append(f"line {item.line_id}: no GTIN")
        if item.price is None:
            found.append(f"line {item.line_id}: no price")
        if item.quantity != item.quantity.to_integral_value() or item.quantity <= 0:
            found.append(f"line {item.line_id}: quantity {item.quantity}")
    a = order.delivery
    if not (a.name and a.street and a.zip_code and a.city):
        found.append("delivery address incomplete")
    return found


def delr_info(order: GalaxusOrder) -> DelrInfo:
    return DelrInfo(order_number=document_number(order), customer_id="", reference=order.order_id,
                    tracking=dummy_tracking(order), address=_address(order),
                    items=tuple(DelrItem(item.supplier_pid, item.gtin, item.quantity) for item in order.items))


def invo_info(order: GalaxusOrder, issuer: DelrAddress, now: datetime) -> InvoInfo:
    """The order's own prices (net), 8.1 % VAT; total rounded to 5 Rappen like A3."""
    items = []
    for item in order.items:
        line = (item.quantity * item.price).quantize(CENT, ROUND_HALF_UP)
        items.append(InvoItem(supplier_pid=item.supplier_pid, ean=item.gtin, description=item.description,
                              quantity=item.quantity, price=item.price, discount=Decimal(0), line_amount=line,
                              vat_rate=VAT_RATE, vat_amount=(line * VAT_RATE / 100).quantize(CENT, ROUND_HALF_UP)))
    net = sum((i.line_amount for i in items), Decimal(0))
    vat = (net * VAT_RATE / 100).quantize(CENT, ROUND_HALF_UP)
    total = ((net + vat) * 20).quantize(Decimal(1), ROUND_HALF_UP) / 20
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return InvoInfo(invoice_number=document_number(order), invoice_date=today, order_number=document_number(order),
                    customer_id="", reference=order.order_id, delivery_from=today, delivery_to=today,
                    total=total.quantize(CENT), vat_total=vat, currency=order.currency or "CHF", qr_reference="",
                    address=_address(order), items=tuple(items), issuer=issuer)


def issuer_address(config: Config) -> DelrAddress:
    """Us, from A3 like the real invoices."""
    if not config.db_connection:
        raise SystemExit("db_connection is not set: our own address comes from A3 (galaxus_issuer_address_number).")
    from .database import SqlAnywhereOrderRepository

    address = SqlAnywhereOrderRepository(config.db_connection, timeout_s=10).address(
        config.galaxus_issuer_address_number)
    if address is None:
        raise SystemExit(f"Address {config.galaxus_issuer_address_number} not found in A3.")
    return address


# --- commands ---------------------------------------------------------------------------------

def _config(dry_run: bool) -> Config:
    config = load_config()
    if config.galaxus_target == "live":
        raise SystemExit("galaxus_target is \"live\" in config.json – the PIT tool only works with the test "
                         "folders. Set it to \"test\" first.")
    if not config.galaxus_supplier_id.strip():
        raise SystemExit("galaxus_supplier_id is not set in config.json (611005).")
    # A copy: never touches the saved config. Everything goes to the test folders (or only to disk).
    return replace(config, galaxus_target="local" if dry_run else "test", ordp_enabled=True)


def fetch(config: Config) -> None:
    client = edi.SftpClient(config)
    inbox = OrderInbox(config, client, config_file().with_name("galaxus_orders.json"), edi.galaxus_dir(config),
                       sftp_inbox=SftpInbox(config, client), on_event=print)
    if config.galaxus_target == "test":
        print(f"Fetching from {edi.in_dir(config)} …")
    else:
        print(f"Dry run: reading {edi.galaxus_dir(config) / 'inbox'} (put test order files there).")
    new = inbox.poll()
    inbox.tick()  # sends the confirmations that are due
    print(f"{len(new)} new order(s): {', '.join(new) or '–'}")
    for record in inbox.records():
        print(f"  {record.order_id}: ORDR {record.ordr_status} {record.ordr_reason} {record.ordr_file}".rstrip())


def list_orders(config: Config) -> None:
    folder = edi.galaxus_dir(config) / "ordp"
    files = sorted(folder.glob("GORDP_*.xml"))
    if not files:
        print(f"No orders in {folder} yet – run 'fetch' first.")
    for path in files:
        order = archived_order(folder, path.stem.split("_")[-1])
        if order is None:
            continue
        kind = {"direct_delivery": "direct", "warehouse_delivery": "warehouse"}.get(order.delivery_type,
                                                                                   order.delivery_type)
        print(f"{order.order_id}  {kind:9} {order.customer_type:16} {len(order.items)} line(s)  "
              f"{', '.join(order.delivery.lines())}")
        for issue in problems(order):
            print(f"    ! {issue}")


def respond(config: Config, order_id: str, only: str, less: list[str] | None = None) -> int:
    order = archived_order(edi.galaxus_dir(config) / "ordp", order_id)
    if order is None:
        print(f"Order {order_id} not received yet – run 'fetch' first.")
        return 1
    try:
        order = without_cancelled(order, less or [])
    except ValueError as exc:
        print(exc)
        return 1
    issues = problems(order)
    if issues:
        print("Can't answer this order automatically:", "; ".join(issues))
        return 1
    supplier = config.galaxus_supplier_id.strip()
    now = datetime.now()
    documents = []
    if only == "ordr":  # a corrected confirmation; not part of "all" – fetch already sent one
        documents.append(("ORDR", ordr_file_name(supplier, order.order_id, now),
                          build_ordr(order.order_id, now), "ordr"))
    if only in ("all", "delr"):
        info = delr_info(order)
        documents.append(("DELR", delr_file_name(supplier, info, now),
                          build_delr(info, info.tracking, dispatched_at=now, generated_at=now), "delr"))
    if only in ("all", "invo"):
        info = invo_info(order, issuer_address(config), now)
        documents.append(("INVO", invo_file_name(supplier, info, now), build_invo(info, config, now, order), "invo"))

    print("Contents: " + ", ".join(f"{i.quantity:f} x {i.supplier_pid}" for i in order.items))
    failed = 0
    for kind, name, data, folder in documents:
        errors = check_ordr(config, data) if kind == "ORDR" else edi.check(config, data)
        edi.archive(edi.galaxus_dir(config) / "pit" / folder, name, data)
        if errors:
            print(f"{kind} {name}: NOT sent, schema errors:\n  " + "\n  ".join(errors))
            failed += 1
            continue
        if config.galaxus_target == "local":
            print(f"{kind} {name}: written to {edi.galaxus_dir(config) / 'pit' / folder} (dry run)")
            continue
        try:
            edi.SftpClient(config).upload(edi.out_dir(config), name, data)
        except Exception as exc:
            print(f"{kind} {name}: upload failed: {exc}")
            failed += 1
            continue
        print(f"{kind} {name}: uploaded to {edi.out_dir(config)}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gtrack.pit", description=__doc__.split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="only write files, never fetch/remove/upload")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fetch", help="pick up the test orders and confirm them (ORDR)")
    commands.add_parser("list", help="show the test orders received so far")
    answer = commands.add_parser("respond", help="send DELR and INVO for a test order")
    answer.add_argument("order_id")
    answer.add_argument("--only", choices=("all", "delr", "invo", "ordr"), default="all")
    answer.add_argument("--less", action="append", default=[], metavar="ARTICLE=PIECES",
                        help="leave out pieces that were cancelled (may be repeated)")
    args = parser.parse_args(argv)

    config = _config(args.dry_run)
    if args.command == "fetch":
        fetch(config)
    elif args.command == "list":
        list_orders(config)
    else:
        return respond(config, args.order_id, args.only, args.less)
    return 0


if __name__ == "__main__":
    sys.exit(main())
