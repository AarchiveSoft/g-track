"""Order data sources: the SQL Anywhere 16 database (via ODBC) and in-memory demo data."""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timedelta

from .mail import MailInfo
from .orders import Order

log = logging.getLogger(__name__)

# Document date of an item: invoice date, else delivery date, else posting date. Checked on the real
# data (2026-10-29): p1_rechnungsdatum is filled for invoices AND delivery notes (status 'l', with
# the delivery-note date), while p1_buchungsdatum stays NULL until an order is posted, so a filter
# on the posting date alone would drop delivery notes. The fallbacks only matter if a date is NULL.
_DOCUMENT_DATE = "COALESCE(ap.p1_rechnungsdatum, ap.p1_lieferdatum, ap.p1_buchungsdatum)"

# Only invoices ('f') and delivery notes ('l') can be shipped; offers, order confirmations etc. aren't
# in art_proto anyway, this just makes it explicit.
_SHIPPABLE = "ds.o1_status IN ('l', 'f')"

# One row per order: art_proto has one row per item, so group and keep the newest document date.
_ORDER_SELECT = f"""
SELECT ds.o1_ordernummer,
       ap.p1_adress_id,
       a.a1_vorname,
       a.a1_name,
       a.a1_plz,
       MAX({_DOCUMENT_DATE}) AS belegdatum,
       ds.o2_spedition,
       ds.o3_versand_tracking_nr,
       ds.o1_user_name_last_update,
       LIST(DISTINCT ap.p2_lagerort ORDER BY ap.p2_lagerort) AS lagerorte,
       ds.o1_status,
       ds.o3_lieferadresse_e_mail,
       a.a1_e_mail
FROM do_stamm ds
JOIN art_proto ap ON ap.p1_ordernummer = ds.o1_ordernummer
JOIN adresse a    ON a.a1_adress_id    = ap.p1_adress_id
"""

_ORDER_GROUP = """
GROUP BY ds.o1_ordernummer, ap.p1_adress_id, a.a1_vorname, a.a1_name, a.a1_plz,
         ds.o2_spedition, ds.o3_versand_tracking_nr, ds.o1_user_name_last_update, ds.o1_status,
         ds.o3_lieferadresse_e_mail, a.a1_e_mail
"""

# Only parcels that get a tracking number: Swiss Post and DPD in all variants ("Post PRIO",
# "DPD COMFORT", ...). Whitelisting is more robust than excluding pickups: o2_spedition is free text
# with many typos ("Abgholt BE", "Flash Kurer"). LIKE is case-insensitive in this database; letters
# ("A-Post", "Briefpost") don't start with Post and stay out. Empty/NULL methods are excluded too.
_SHIPPED_ONLY = """
  AND (ds.o2_spedition LIKE 'Post%' OR ds.o2_spedition LIKE 'DPD%')
"""

# Personal phones: orders last saved by this user.
USER_ORDERS_SQL = _ORDER_SELECT + f"""
WHERE {_DOCUMENT_DATE} >= ?
  AND {_SHIPPABLE}
  AND ds.o1_user_name_last_update = ?
""" + _SHIPPED_ONLY + _ORDER_GROUP + """
ORDER BY belegdatum DESC
"""

# Shared phones: orders with at least one item in this stock location (mixed orders count for both).
# Filtering in a subquery keeps all of the order's items, so the location list stays complete.
LOCATION_ORDERS_SQL = _ORDER_SELECT + f"""
WHERE {_DOCUMENT_DATE} >= ?
  AND {_SHIPPABLE}
  AND ds.o1_ordernummer IN (SELECT p.p1_ordernummer FROM art_proto p
                            WHERE p.p2_lagerort = ?
                              AND COALESCE(p.p1_rechnungsdatum, p.p1_lieferdatum, p.p1_buchungsdatum) >= ?)
""" + _SHIPPED_ONLY + _ORDER_GROUP + """
ORDER BY belegdatum DESC
"""

ORDER_BY_NUMBER_SQL = _ORDER_SELECT + """
WHERE ds.o1_ordernummer = ?
""" + _ORDER_GROUP

RECENT_USERS_SQL = f"""
SELECT DISTINCT ds.o1_user_name_last_update
FROM do_stamm ds
JOIN art_proto ap ON ap.p1_ordernummer = ds.o1_ordernummer
WHERE {_DOCUMENT_DATE} >= ?
  AND ds.o1_user_name_last_update IS NOT NULL
ORDER BY 1
"""

# Guarded write: only if the cell still holds the value read just before (no lost updates).
# NULLIF: an emptied cell (undo of the only number) goes back to NULL, like an order that never had
# a number, instead of an empty string the ERP might treat as "has a tracking number".
UPDATE_TRACKING_SQL = """
UPDATE do_stamm
SET o3_versand_tracking_nr = NULLIF(?, '')
WHERE o1_ordernummer = ?
  AND COALESCE(o3_versand_tracking_nr, '') = ?
"""

# Watchdog / phone check: just the tracking cells of a few orders, in one query.
# The IN list gets one "?" per order number (at most MAX_CHECK_ORDERS).
TRACKING_CELLS_SQL = "SELECT o1_ordernummer, o3_versand_tracking_nr FROM do_stamm WHERE o1_ordernummer IN ({})"
MAX_CHECK_ORDERS = 100

# Customer email: who gets the tracking link. The delivery address's email first (the parcel's
# recipient), else the customer's. Checked on the real data (2026-11-02, last 30 days): the customer
# email is a single valid address for 96% of orders; the delivery email differs in ~3% and fills 6
# of the 33 orders without a customer email. a1_sprache: 'd', 'f' or 'e'.
MAIL_INFO_SQL = """
SELECT FIRST ds.o3_lieferadresse_e_mail, a.a1_e_mail, a.a1_sprache, ds.o2_spedition
FROM do_stamm ds
JOIN art_proto ap ON ap.p1_ordernummer = ds.o1_ordernummer
JOIN adresse a    ON a.a1_adress_id    = ap.p1_adress_id
WHERE ds.o1_ordernummer = ?
ORDER BY ap.p1_adress_id
"""

TRACKING_WIDTH_SQL = """
SELECT c.width
FROM SYS.SYSTABCOL c
JOIN SYS.SYSTAB t ON t.table_id = c.table_id
WHERE t.table_name = 'do_stamm' AND c.column_name = 'o3_versand_tracking_nr'
"""


# do_stamm.o1_status → what the phone shows next to the date.
DOCUMENT_TYPES = {"f": "invoice", "l": "delivery_note"}


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else None


def _order_from_row(row) -> Order:
    return Order(
        order_number=_text(row[0]),
        address_id=_text(row[1]),
        first_name=_text(row[2]),
        last_name=_text(row[3]),
        zip_code=_text(row[4]),
        document_date=_date(row[5]),
        document_type=DOCUMENT_TYPES.get(_text(row[10]), ""),
        shipping=_text(row[6]),
        # Raw, not stripped: the guarded UPDATE compares against exactly this value.
        tracking="" if row[7] is None else str(row[7]),
        saved_by=_text(row[8]),
        locations=tuple(part.strip() for part in _text(row[9]).split(",") if part.strip()),
        delivery_email=_text(row[11]),
        customer_email=_text(row[12]),
    )


class SqlAnywhereOrderRepository:
    """Opens a short-lived ODBC connection per call (the HTTP server is multi-threaded)."""

    def __init__(self, connection_string: str, timeout_s: int = 5) -> None:
        self.connection_string = connection_string
        self.timeout_s = timeout_s

    def _connect(self):
        import pyodbc  # imported lazily so demo mode works without the driver

        connection = pyodbc.connect(self.connection_string, timeout=self.timeout_s, autocommit=False)
        try:
            # Don't hang if the ERP holds a lock on the row; fail after 5 s instead.
            connection.execute("SET TEMPORARY OPTION blocking_timeout = '5000'")
        except pyodbc.Error as exc:
            log.debug("blocking_timeout not set: %s", exc)
        return connection

    def _query(self, sql: str, *params) -> list:
        # Note: pyodbc's "with connection" only commits, it doesn't close; close explicitly.
        connection = self._connect()
        try:
            return connection.execute(sql, *params).fetchall()
        finally:
            connection.close()

    def recent_orders(self, since: date, user: str | None = None, location: str | None = None) -> list[Order]:
        if location:
            rows = self._query(LOCATION_ORDERS_SQL, since, int(location), since)
        else:
            rows = self._query(USER_ORDERS_SQL, since, user)
        return [_order_from_row(row) for row in rows]

    def get_order(self, order_number: str) -> Order | None:
        rows = self._query(ORDER_BY_NUMBER_SQL, order_number)
        return _order_from_row(rows[0]) if rows else None

    def update_tracking(self, order_number: str, expected: str, new: str) -> int:
        connection = self._connect()
        try:
            cursor = connection.execute(UPDATE_TRACKING_SQL, new, order_number, expected)
            changed = cursor.rowcount
            if changed == 1:
                connection.commit()
            else:
                connection.rollback()
            return changed
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def tracking_max_length(self) -> int | None:
        rows = self._query(TRACKING_WIDTH_SQL)
        return int(rows[0][0]) if rows and rows[0][0] else None

    def tracking_cells(self, order_numbers: list[str]) -> dict[str, str]:
        # o1_ordernummer is an integer column: anything else would make the whole query fail.
        numbers = [n for n in dict.fromkeys(order_numbers) if n.isdigit()][:MAX_CHECK_ORDERS]
        if not numbers:
            return {}
        sql = TRACKING_CELLS_SQL.format(", ".join("?" for _ in numbers))
        return {_text(row[0]): "" if row[1] is None else str(row[1]) for row in self._query(sql, *numbers)}

    def recent_users(self, since: date) -> list[str]:
        return [_text(row[0]) for row in self._query(RECENT_USERS_SQL, since) if _text(row[0])]

    def mail_info(self, order_number: str) -> MailInfo | None:
        if not order_number.isdigit():  # integer column
            return None
        rows = self._query(MAIL_INFO_SQL, order_number)
        if not rows:
            return None
        row = rows[0]
        return MailInfo(delivery_email=_text(row[0]), customer_email=_text(row[1]),
                        language=_text(row[2]).lower(), shipping=_text(row[3]))

    def update_statement(self) -> str:
        return UPDATE_TRACKING_SQL


class DemoOrderRepository:
    """Made-up orders for trying the app without database access (no db_connection configured)."""

    MAX_LENGTH = 60

    def __init__(self) -> None:
        self._lock = threading.Lock()
        today = date.today()
        # Paul Wagner has no email address (shows the "no email" warning on the phone).
        people = [
            ("1001", "Anna", "Becker", "80331"), ("1002", "Jonas", "Weber", "10115"),
            ("1003", "Lena", "Schmitt", "50667"), ("1004", "Paul", "Wagner", "20095"),
            ("1005", "Mia", "Hoffmann", "70173"), ("1006", "Felix", "Schulz", "01067"),
        ]
        self._orders: dict[str, Order] = {}
        stock = [("1",), ("2",), ("1", "2"), ("2",), ("1",), ("2",)]
        for i, (addr, first, last, zip_code) in enumerate(people):
            number = str(240500 + i)
            self._orders[number] = Order(
                order_number=number, address_id=addr, first_name=first, last_name=last, zip_code=zip_code,
                document_date=today - timedelta(days=i), document_type="delivery_note" if i == 1 else "invoice", shipping="DHL Paket" if i % 2 else "UPS Standard",
                tracking="JJD000390000000001" if i == 2 else "", saved_by="demo", locations=stock[i],
                customer_email="" if first == "Paul" else f"{first.lower()}@example.com",
            )

    def recent_orders(self, since: date, user: str | None = None, location: str | None = None) -> list[Order]:
        with self._lock:
            orders = [o for o in self._orders.values() if o.document_date and o.document_date >= since
                      and (not location or location in o.locations)]
        return sorted(orders, key=lambda o: o.document_date, reverse=True)

    def get_order(self, order_number: str) -> Order | None:
        with self._lock:
            return self._orders.get(order_number)

    def tracking_cells(self, order_numbers: list[str]) -> dict[str, str]:
        with self._lock:
            return {n: self._orders[n].tracking for n in order_numbers if n in self._orders}

    def simulate_erp_save(self, order_number: str, tracking: str) -> None:
        """For tests: the ERP writes its (old) copy of the field back, bypassing the guard."""
        with self._lock:
            order = self._orders[order_number]
            self._orders[order_number] = Order(**{**order.__dict__, "tracking": tracking})

    def update_tracking(self, order_number: str, expected: str, new: str) -> int:
        with self._lock:
            order = self._orders.get(order_number)
            if order is None or (order.tracking or "") != expected:
                return 0
            self._orders[order_number] = Order(**{**order.__dict__, "tracking": new})
            return 1

    def tracking_max_length(self) -> int | None:
        return self.MAX_LENGTH

    def recent_users(self, since: date) -> list[str]:
        return ["demo"]

    def mail_info(self, order_number: str) -> MailInfo | None:
        with self._lock:
            order = self._orders.get(order_number)
        if order is None:
            return None
        return MailInfo(delivery_email=order.delivery_email, customer_email=order.customer_email,
                        language="d", shipping=order.shipping)

    def update_statement(self) -> str:
        return UPDATE_TRACKING_SQL
