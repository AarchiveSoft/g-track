"""Build the receiver's working parts (config, orders, HTTP API, watchdog, mail queue), shared by the
window and the background mode."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .api import Api, ApiEvents
from .config import Config, config_file, load_config, save_config
from .delr import DelrQueue, SftpUploader
from .galaxus import GalaxusParcels
from .database import DemoOrderRepository, SqlAnywhereOrderRepository
from .mail import MailQueue, SmtpSender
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
    api: Api
    server: ReceiverServer


def build_services(events: ApiEvents, default_host: Callable[[], str]) -> Services:
    c = load_config()
    store = ScanStore(c.csv_path())
    repository = SqlAnywhereOrderRepository(c.db_connection) if c.db_connection else DemoOrderRepository()
    orders = OrderService(repository, c.db_dry_run, c.order_lookback_days, c.tracking_max_length)
    users = UserDirectory(c, lambda: save_config(c))
    # Runs on the watchdog thread; QtApiEvents hands it to the GUI thread.
    watchdog = AssignmentWatchdog(
        orders, on_lost=lambda order, number, actor: events.assignment_lost(lost_message(order, number, actor)))
    # Sends on its own thread; failures are reported like watchdog warnings.
    mail = MailQueue(c, repository, SmtpSender(c), config_file().with_name("mail_queue.json"),
                     on_event=events.order_changed)
    # Galaxus dispatch notifications; held/failed ones are reported like watchdog warnings.
    delr_dir = Path(c.delr_archive_dir) if c.delr_archive_dir else config_file().with_name("delr")
    delr = DelrQueue(c, repository, SftpUploader(c), config_file().with_name("delr_queue.json"), delr_dir,
                     on_event=events.order_changed)
    # The Api reads config.token on every request, so token changes apply at once.
    api = Api(c, store, orders, users, events, default_host=default_host, watchdog=watchdog, mail=mail,
              delr=delr, galaxus=GalaxusParcels(orders, repository, c.galaxus_customer_ids, delr))
    return Services(c, store, orders, users, watchdog, mail, delr, api, ReceiverServer(api))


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
