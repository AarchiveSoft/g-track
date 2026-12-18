"""Order data sources: the SQL Anywhere 16 database (via ODBC) and in-memory demo data."""

from __future__ import annotations

import logging
import re
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal

from .a3entry import EnteredLine, EnteredOrder
from .delr import DelrAddress, DelrInfo, DelrItem
from .invo import InvoInfo, InvoItem
from .mail import MailInfo
from .orders import Order, OrderLocked

log = logging.getLogger(__name__)

# Document date of an item: invoice date, else delivery date, else posting date. Checked on the real
# data (2026-10-29): p1_rechnungsdatum is filled for invoices AND delivery notes (status 'l', with
# the delivery-note date), while p1_buchungsdatum stays NULL until an order is posted, so a filter
# on the posting date alone would drop delivery notes. The fallbacks only matter if a date is NULL.
_DOCUMENT_DATE = "COALESCE(ap.p1_rechnungsdatum, ap.p1_lieferdatum, ap.p1_buchungsdatum)"

# When an item was last saved in the ERP (date and time, never NULL). The order list is sorted by it:
# an order created a week ago and saved again today, once the goods arrived, belongs at the top. The
# document date often keeps the creation date (checked 2026-12-15: ~10% of items saved later than
# their document date). G-Track's own writes go to do_stamm, so assigning doesn't move an order.
_LAST_SAVED = "ap.p1_verarb_datum"

# Recent = a document date or the last save within the lookback days.
_RECENT = f"({_DOCUMENT_DATE} >= ? OR {_LAST_SAVED} >= ?)"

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
WHERE {_RECENT}
  AND {_SHIPPABLE}
  AND ds.o1_user_name_last_update = ?
""" + _SHIPPED_ONLY + _ORDER_GROUP + """
ORDER BY MAX(ap.p1_verarb_datum) DESC
"""

# Shared phones: orders with at least one item in this stock location (mixed orders count for both).
# Filtering in a subquery keeps all of the order's items, so the location list stays complete.
LOCATION_ORDERS_SQL = _ORDER_SELECT + f"""
WHERE {_RECENT}
  AND {_SHIPPABLE}
  AND ds.o1_ordernummer IN (SELECT ap.p1_ordernummer FROM art_proto ap
                            WHERE ap.p2_lagerort = ?
                              AND {_RECENT})
""" + _SHIPPED_ONLY + _ORDER_GROUP + """
ORDER BY MAX(ap.p1_verarb_datum) DESC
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

# Galaxus DELR (gtrack/delr.py). Checked on the real data (2026-12-01): Galaxus orders keep the Galaxus
# order ID in o1_referenz (9 digits, "SVC..." for service cases); the delivery address is split as
# _2 name, _3 addition, _4 street (sometimes o2_lieferadresse_6 instead), _5 ZIP, o3_lieferadresse_7 city.
# The warehouse's department ("Receiving Wohlen", printed under the name) is in o3_lieferadresse_branche.
DELR_HEADER_SQL = """
SELECT FIRST ap.p1_adress_id, ds.o1_referenz, ds.o3_versand_tracking_nr,
       ds.o2_lieferadresse_2, ds.o2_lieferadresse_3, ds.o2_lieferadresse_4, ds.o2_lieferadresse_6,
       ds.o2_lieferadresse_5, ds.o3_lieferadresse_7, li.la1_alpha_2, ds.o3_lieferadresse_branche
FROM do_stamm ds
JOIN art_proto ap      ON ap.p1_ordernummer = ds.o1_ordernummer
LEFT JOIN land_iso li  ON li.la1_id = ds.o3_lieferadresse_land_id
WHERE ds.o1_ordernummer = ?
ORDER BY ap.p1_adress_id
"""

# Product lines only: text lines have no article, shipping-cost lines are flagged.
DELR_ITEMS_SQL = """
SELECT ap.p1_artikelnummer, r.r2_ean_nummer, ap.p1_menge
FROM art_proto ap
JOIN artikel r ON r.r1_artikel_id = ap.p1_artikel_id
WHERE ap.p1_ordernummer = ?
  AND COALESCE(ap.p2_versandkostenartikel, 'n') <> 'j'
  AND ap.p1_menge > 0
ORDER BY ap.p1_art_proto_id
"""

# Galaxus invoices: by invoice address (d1o1_adress_id = the Galaxus customer), one per order.
INVO_LIST_SQL = """
SELECT ds.o1_ordernummer, ds.d1o1_rechnungsnummer
FROM do_stamm ds
WHERE ds.d1o1_rechnungsnummer IS NOT NULL AND ds.o1_status = 'f'
  AND ds.d1_rechnungsdatum >= ? AND ds.d1o1_adress_id IN ({ids})
ORDER BY ds.d1o1_rechnungsnummer
"""

INVO_HEADER_SQL = """
SELECT ds.d1o1_rechnungsnummer, ds.d1_rechnungsdatum, ds.d1o1_adress_id, ds.o1_referenz,
       ds.d1o1_lieferdatum_von, ds.d1o1_lieferdatum_bis, ds.d1o1_betrag, ds.d1o1_mwstbetrag, ds.d1o1_waehrung,
       ds.d1o1_referenz_identifikation,
       ds.o2_lieferadresse_2, ds.o2_lieferadresse_3, ds.o2_lieferadresse_4, ds.o2_lieferadresse_6,
       ds.o2_lieferadresse_5, ds.o3_lieferadresse_7, li.la1_alpha_2, ds.o3_lieferadresse_branche
FROM do_stamm ds
LEFT JOIN land_iso li ON li.la1_id = ds.o3_lieferadresse_land_id
WHERE ds.o1_ordernummer = ? AND ds.o1_status = 'f' AND ds.d1o1_rechnungsnummer IS NOT NULL
"""

# Every line with an amount or a quantity (pure text lines have neither); the VAT rate is the one of
# the line's VAT code valid on the invoice date (mwst_detail keeps the history of each code).
INVO_ITEMS_SQL = """
SELECT ap.p1_artikelnummer, r.r2_ean_nummer, ap.p1_bezeichnung, ap.p1_menge, ap.p1_preis, ap.p1_positionsrabatt,
       ap.p1_betrag, ap.p1_mwst_betrag, ap.p2_versandkostenartikel,
       (SELECT FIRST md.m1_satz FROM mwst_detail md
        WHERE md.mwstcode = ap.p1_pos_mwstcode AND md.m1_gueltig_ab <= ?
        ORDER BY md.m1_gueltig_ab DESC)
FROM art_proto ap
LEFT JOIN artikel r ON r.r1_artikel_id = ap.p1_artikel_id
WHERE ap.p1_ordernummer = ? AND (ap.p1_menge <> 0 OR ap.p1_betrag <> 0)
ORDER BY ap.p1_art_proto_id
"""

ADDRESS_SQL = """
SELECT a.a1_name, a.a1_vorname, a.a1_strasse, a.a1_plz, a.a1_ort, a.a1_land_iso
FROM adresse a
WHERE a.a1_adressnummer = ?
"""

# A3 entry (gtrack/a3entry.py). Checked on the real data (2026-12-17): a new order ("a") has its lines
# only in auftrag_detail (art_proto gets them on delivery), joined by do_stamm.d1o1_id; o1_anzahl is
# the quantity, o1_preis the list price, o1_positionsrabatt the customer discount in percent. Text lines
# have no article number. Stock and article check as in Alex's GambioToA3.ps1 (stock place 1 = Ittigen).
ENTRY_STOCK_SQL = """
SELECT a.r1_artikelnummer,
       COALESCE((SELECT SUM(lb.lb1_bestand) FROM lager_bestand lb
                 WHERE lb.lb1_lager_platz_id = 1 AND lb.lb1_lager_status = 'l'
                   AND lb.lb1_artikel_id = a.r1_artikel_id), 0)
FROM artikel a
WHERE a.r1_gesperrt = 'n' AND a.r1_artikelnummer IN ({})
"""

ENTRY_BY_REFERENCE_SQL = """
SELECT o1_ordernummer FROM do_stamm WHERE o1_referenz = ? AND d1o1_adress_id = ? ORDER BY o1_ordernummer
"""

ENTRY_BY_USER_SQL = """
SELECT o1_ordernummer FROM do_stamm
WHERE LOWER(o1_user_name_last_update) = ? AND d1o1_erfassungsdatum >= ?
ORDER BY o1_ordernummer
"""

ENTRY_ORDER_SQL = """
SELECT o1_status, d1o1_adress_id, o1_referenz, o2_lieferadresse_5, o3_lieferadresse_7, d1o1_id,
       COALESCE(NULLIF(o2_lieferadresse_4, ''), o2_lieferadresse_6)
FROM do_stamm WHERE o1_ordernummer = ?
"""

ENTRY_LINES_SQL = """
SELECT o1_artikelnummer, o1_anzahl, o2_rueckstand, o1_preis, o1_positionsrabatt
FROM auftrag_detail
WHERE o1_ordernummer = ? AND o1_artikelnummer IS NOT NULL AND COALESCE(o2_versandkostenartikel, 'n') <> 'j'
ORDER BY o1_id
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


# SQL Anywhere error -210: "User 'org' has the row in 'do_stamm' locked" (German: "Benutzer 'org' hat die
# Zeile ... gesperrt"). Happens when the order is open in the ERP: after blocking_timeout the
# statement gives up. Keep it well under the phone's 5 s read timeout: an assignment can wait twice
# (read the order, then update it), and a phone that times out first only says "Server nicht
# verfügbar" instead of who has the order open (seen 2026-12-16 with a 5 s blocking_timeout). Seen 2026-11-13; the phone used to say "Datenbank nicht erreichbar".
_ROW_LOCKED = "(-210)"
BLOCKING_TIMEOUT_MS = 1500
# The ERP user who has the order open. str() of a pyodbc error also quotes the SQLSTATE ('40001'), so
# match the user by the word in front of it (German or English driver messages).
_LOCKED_BY = re.compile(r"(?:Benutzer|User) '([^']+)'", re.IGNORECASE)


def locked_message(order_number: str, error_text: str) -> str:
    """The German message for the phone, naming the ERP user who has the order open if known."""
    match = _LOCKED_BY.search(error_text)
    who = f" (Benutzer {match.group(1)})" if match else ""
    return f"Auftrag {order_number} ist im ERP gerade geöffnet{who}. Bitte dort schliessen und erneut zuordnen."


@contextmanager
def _explain_lock(order_number: str):
    """Turns the ERP's row lock into OrderLocked; other database errors pass unchanged."""
    try:
        yield
    except Exception as exc:
        if _ROW_LOCKED in str(exc):
            log.warning("Order %s is locked in the ERP: %s", order_number, exc)
            raise OrderLocked(locked_message(order_number, str(exc))) from exc
        raise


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
            connection.execute(f"SET TEMPORARY OPTION blocking_timeout = '{BLOCKING_TIMEOUT_MS}'")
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
            rows = self._query(LOCATION_ORDERS_SQL, since, since, int(location), since, since)
        else:
            rows = self._query(USER_ORDERS_SQL, since, since, user)
        return [_order_from_row(row) for row in rows]

    def get_order(self, order_number: str) -> Order | None:
        with _explain_lock(order_number):
            rows = self._query(ORDER_BY_NUMBER_SQL, order_number)
        return _order_from_row(rows[0]) if rows else None

    def update_tracking(self, order_number: str, expected: str, new: str) -> int:
        connection = self._connect()
        try:
            with _explain_lock(order_number):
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

    def delr_info(self, order_number: str) -> DelrInfo | None:
        if not order_number.isdigit():  # integer column
            return None
        connection = self._connect()
        try:
            header = connection.execute(DELR_HEADER_SQL, order_number).fetchall()
            if not header:
                return None
            items = connection.execute(DELR_ITEMS_SQL, order_number).fetchall()
        finally:
            connection.close()
        row = header[0]
        street = _text(row[5]) or _text(row[6])
        return DelrInfo(
            order_number=order_number,
            customer_id=_text(row[0]),
            reference=_text(row[1]),
            tracking="" if row[2] is None else str(row[2]),
            address=DelrAddress(name=_text(row[3]), name2=_text(row[4]) or _text(row[10]), street=street, zip_code=_text(row[7]),
                                city=_text(row[8]), country_code=_text(row[9]).upper() or "CH"),
            items=tuple(DelrItem(_text(i[0]), _text(i[1]), Decimal(str(i[2]))) for i in items),
        )

    def galaxus_invoices(self, since: date, customer_ids: list[str]) -> list[tuple[str, str]]:
        ids = [int(c) for c in customer_ids if str(c).strip().isdigit()]
        if not ids:
            return []
        connection = self._connect()
        try:
            rows = connection.execute(INVO_LIST_SQL.format(ids=", ".join("?" * len(ids))),
                                      datetime.combine(since, datetime.min.time()), *ids).fetchall()
        finally:
            connection.close()
        return [(_text(r[0]), _text(r[1])) for r in rows]

    def invo_info(self, order_number: str) -> InvoInfo | None:
        connection = self._connect()
        try:
            row = connection.execute(INVO_HEADER_SQL, order_number).fetchone()
            if row is None:
                return None
            items = connection.execute(INVO_ITEMS_SQL, row[1], order_number).fetchall()
        finally:
            connection.close()
        money = lambda value: Decimal(str(value)) if value is not None else Decimal(0)  # noqa: E731
        return InvoInfo(
            invoice_number=_text(row[0]),
            invoice_date=row[1],
            order_number=order_number,
            customer_id=_text(row[2]),
            reference=_text(row[3]),
            delivery_from=row[4],
            delivery_to=row[5],
            total=money(row[6]),
            vat_total=money(row[7]),
            currency=_text(row[8]).upper() or "CHF",
            qr_reference=_text(row[9]),
            address=DelrAddress(name=_text(row[10]), name2=_text(row[11]) or _text(row[17]),
                                street=_text(row[12]) or _text(row[13]), zip_code=_text(row[14]),
                                city=_text(row[15]), country_code=_text(row[16]).upper() or "CH"),
            items=tuple(InvoItem(supplier_pid=_text(i[0]), ean=_text(i[1]), description=_text(i[2]),
                                 quantity=money(i[3]), price=money(i[4]), discount=money(i[5]),
                                 line_amount=money(i[6]), vat_amount=money(i[7]),
                                 shipping=_text(i[8]).lower() == "j",
                                 vat_rate=None if i[9] is None else Decimal(str(i[9])))
                        for i in items),
        )

    def address(self, address_number: str) -> DelrAddress | None:
        if not str(address_number).strip().isdigit():
            return None
        connection = self._connect()
        try:
            row = connection.execute(ADDRESS_SQL, int(address_number)).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        name = " ".join(p for p in (_text(row[1]), _text(row[0])) if p)
        return DelrAddress(name=name, name2="", street=_text(row[2]), zip_code=_text(row[3]), city=_text(row[4]),
                           country_code=_text(row[5]).upper() or "CH")

    def update_statement(self) -> str:
        return UPDATE_TRACKING_SQL

    # --- A3 entry ----------------------------------------------------------------------------

    def entry_stock(self, articles: list[str]) -> dict[str, Decimal]:
        if not articles:
            return {}
        rows = self._query(ENTRY_STOCK_SQL.format(", ".join("?" * len(articles))), *articles)
        return {_text(r[0]): Decimal(str(r[1] or 0)) for r in rows}

    def entry_orders_with_reference(self, reference: str, customer_id: str) -> list[str]:
        if not str(customer_id).isdigit():
            return []
        return [str(r[0]) for r in self._query(ENTRY_BY_REFERENCE_SQL, reference, int(customer_id))]

    def entry_orders_saved_by(self, user: str, since: datetime) -> list[str]:
        return [str(r[0]) for r in self._query(ENTRY_BY_USER_SQL, user.lower(), since)]

    def entered_order(self, order_number: str) -> EnteredOrder | None:
        if not str(order_number).isdigit():
            return None
        connection = self._connect()
        try:
            head = connection.execute(ENTRY_ORDER_SQL, int(order_number)).fetchone()
            if head is None:
                return None
            lines = connection.execute(ENTRY_LINES_SQL, head[5]).fetchall()
        finally:
            connection.close()

        def dec(value) -> Decimal | None:
            return None if value is None else Decimal(str(value))

        return EnteredOrder(
            order_number=str(order_number), status=_text(head[0]), customer_id=_text(head[1]),
            reference=_text(head[2]), delivery_zip=_text(head[3]), delivery_city=_text(head[4]),
            delivery_street=_text(head[6]),
            lines=tuple(EnteredLine(_text(r[0]), dec(r[1]) or Decimal(0), dec(r[2]) or Decimal(0), dec(r[3]),
                                    dec(r[4])) for r in lines))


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

    def delr_info(self, order_number: str) -> DelrInfo | None:
        """Demo orders aren't Galaxus orders unless their customer is listed in galaxus_customer_ids."""
        with self._lock:
            order = self._orders.get(order_number)
        if order is None:
            return None
        return DelrInfo(order_number=order_number, customer_id=order.address_id, reference="900" + order_number,
                        tracking=order.tracking,
                        address=DelrAddress(f"{order.first_name} {order.last_name}", "", "Musterstrasse 1",
                                            order.zip_code, "Musterstadt", "CH"),
                        items=(DelrItem("DEMO-1", "7612345678900", Decimal(1)),))

    def galaxus_invoices(self, since: date, customer_ids: list[str]) -> list[tuple[str, str]]:
        return []  # the demo has no invoices

    def invo_info(self, order_number: str) -> InvoInfo | None:
        return None

    def address(self, address_number: str) -> DelrAddress | None:
        return None

    def update_statement(self) -> str:
        return UPDATE_TRACKING_SQL

    # A3 entry: the demo has no A3, so nothing exists and every article is missing.
    def entry_stock(self, articles: list[str]) -> dict[str, Decimal]:
        return {}

    def entry_orders_with_reference(self, reference: str, customer_id: str) -> list[str]:
        return []

    def entry_orders_saved_by(self, user: str, since: datetime) -> list[str]:
        return []

    def entered_order(self, order_number: str):
        return None
