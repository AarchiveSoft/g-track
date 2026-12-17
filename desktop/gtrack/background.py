"""The receiver without window or tray: what the scheduled task runs at boot, before anyone signs in."""

from __future__ import annotations

import logging
import time

from .delr import describe as delr_mode
from .mail import describe as mail_mode
from .invo import describe as invo_mode
from .ordp import describe as ordp_mode
from .a3entry import describe as entry_mode
from .pairing import local_ipv4_addresses
from .services import build_services, db_mode
from .store import Scan

log = logging.getLogger(__name__)


class LogEvents:
    """Implements api.ApiEvents. Nobody is watching in the background, so everything goes to the log."""

    def scan_received(self, scan: Scan, client: str) -> None:
        log.info("Received %s from %s", scan.tracking_number, client)

    def pinged(self, client: str) -> None:
        log.info("Connection test from %s", client)

    def order_changed(self, text: str) -> None:
        log.info("%s", text)

    def assignment_lost(self, text: str) -> None:
        log.warning("%s", text)


def _first_address() -> str:
    addresses = local_ipv4_addresses()
    return addresses[0] if addresses else ""


def run() -> int:
    """Serve until the process is ended (task stopped, window takes over, or shutdown)."""
    services = build_services(LogEvents(), default_host=_first_address)
    port = services.config.port
    try:
        services.server.start(port)
    except OSError as exc:
        # The task starts us again within 5 minutes.
        log.error("Cannot listen on port %s: %s", port, exc)
        return 1
    services.watchdog.start()
    services.mail.start()
    services.delr.start()
    services.ordp.start()
    services.entry.start()
    services.invo.start()
    log.info("Running in the background. %s. %s. %s. %s. %s. %s", db_mode(services.config, services.orders.dry_run)[0],
             mail_mode(services.config), delr_mode(services.config), ordp_mode(services.config),
             entry_mode(services.config), invo_mode(services.config))
    while True:
        time.sleep(3600)  # sleep() (unlike Event.wait()) still lets Ctrl+C through in a console
