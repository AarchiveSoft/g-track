"""Build the receiver's working parts (config, orders, HTTP API, watchdog, mail queue), shared by the
window and the background mode."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .api import Api, ApiEvents
from .config import Config, ConfigUnreadable, config_file, load_config, save_fields
from . import edi
from .delr import DelrQueue
from .galaxus import GalaxusParcels
from .database import DemoOrderRepository, SqlAnywhereOrderRepository
from .mail import MailQueue, SmtpSender
from .invo import InvoQueue
from .ordp import OrderInbox, SftpInbox, archived_order
from .orders import OrderService
from .server import ReceiverServer
from .store import ScanStore
from .users import UserDirectory
from .watchdog import AssignmentWatchdog


@dataclass
class Services:
    config: Config
    store: ScanStore
    orders: OrderService
    users: UserDirectory
    watchdog: AssignmentWatchdog
    mail: MailQueue
    delr: DelrQueue
    ordp: OrderInbox
    invo: InvoQueue
    api: Api
    server: ReceiverServer


log = logging.getLogger(__name__)


def _save_users(config: Config) -> None:
    try:
        save_fields(config, "users", "locations")
    except ConfigUnreadable as exc:  # being edited by hand: keep it running, but say so in the log
        log.error("Users/locations NOT saved, config.json is broken: %s", exc)


def build_services(events: ApiEvents, default_host: Callable[[], str]) -> Services:
    c = load_config()
    store = ScanStore(c.csv_path())
    repository = SqlAnywhereOrderRepository(c.db_connection) if c.db_connection else DemoOrderRepository()
    orders = OrderService(repository, c.db_dry_run, c.order_lookback_days, c.tracking_max_length)
    users = UserDirectory(c, lambda: _save_users(c))
    # Runs on the watchdog thread; QtApiEvents hands it to the GUI thread.
    watchdog = AssignmentWatchdog(
        orders, on_lost=lambda order, number, actor: events.assignment_lost(lost_message(order, number, actor)))
    # Sends on its own thread; failures are reported like watchdog warnings.
    mail = MailQueue(c, repository, SmtpSender(c), config_file().with_name("mail_queue.json"),
                     on_event=events.order_changed)
    # Galaxus dispatch notifications; held/failed ones are reported like watchdog warnings.
    sftp = edi.SftpClient(c)
    delr = DelrQueue(c, repository, sftp, config_file().with_name("delr_queue.json"), edi.galaxus_dir(c) / "delr",
                     on_event=events.order_changed)
    # Incoming Galaxus orders: announced in the window and by email, confirmed at once.
    ordp = OrderInbox(c, sftp, config_file().with_name("galaxus_orders.json"), edi.galaxus_dir(c),
                      sftp_inbox=SftpInbox(c, sftp), sender=SmtpSender(c), on_event=events.order_changed)
    # Galaxus invoices from A3; the received order adds Galaxus's line numbers.
    invo = InvoQueue(c, repository, sftp, config_file().with_name("invo_queue.json"), edi.galaxus_dir(c) / "invo",
                     find_order=lambda order_id: archived_order(edi.galaxus_dir(c) / "ordp", order_id),
                     on_event=events.order_changed)
    # The Api reads config.token on every request, so token changes apply at once.
    api = Api(c, store, orders, users, events, default_host=default_host, watchdog=watchdog, mail=mail,
              delr=delr, galaxus=GalaxusParcels(orders, repository, c.galaxus_customer_ids, delr))
    return Services(c, store, orders, users, watchdog, mail, delr, ordp, invo, api, ReceiverServer(api))


def lost_message(order_number: str, tracking_number: str, actor: str) -> str:
    return (f"{tracking_number} ist nicht mehr in Auftrag {order_number} (zugeordnet von {actor}) – "
            f"im ERP überschrieben? Auftrag schliessen und in der App erneut zuordnen.")


def db_mode(config: Config, dry_run: bool) -> tuple[str, str]:
    """Text and status ("ok" / "warning") describing which database is used."""
    if not config.db_connection:
        return "Demo-Aufträge (keine Datenbank eingerichtet)", "warning"
    if dry_run:
        return "Datenbank: Testmodus – Änderungen werden nur angezeigt", "warning"
    return "Datenbank: live", "ok"
