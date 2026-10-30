"""Validate incoming scans and append them to the CSV file, ignoring repeated deliveries."""

from __future__ import annotations

import csv
import logging
import re
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# Same columns as the old PowerShell receiver, so existing CSV files can be continued.
COLUMNS = ["ReceivedAt", "ScannedAt", "TrackingNumber", "Carrier", "Device", "BarcodeFormat", "ScanId"]

TRACKING_NUMBER = re.compile(r"^[A-Za-z0-9]{4,64}$")
SCAN_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")
MAX_TEXT = 80


class InvalidScan(ValueError):
    """The request body is not a usable scan."""


class StoreUnavailable(OSError):
    """The CSV file can't be written right now (e.g. opened in Excel); the phone should retry."""


@dataclass(frozen=True)
class Scan:
    received_at: datetime
    scanned_at: str
    tracking_number: str
    carrier: str
    device: str
    barcode_format: str
    scan_id: str

    def row(self) -> list[str]:
        return [
            self.received_at.strftime("%Y-%m-%d %H:%M:%S"),
            self.scanned_at,
            self.tracking_number,
            self.carrier,
            self.device,
            self.barcode_format,
            self.scan_id,
        ]


def _clean(value: Any) -> str:
    """Make free text safe for a CSV that is opened in Excel (no control chars, no formulas)."""
    text = re.sub(r"[\x00-\x1f\x7f;\"]", " ", str(value or "")).strip()[:MAX_TEXT]
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def scan_from_payload(payload: Any, received_at: datetime | None = None) -> Scan:
    """Build a Scan from the app's JSON body or raise InvalidScan."""
    if not isinstance(payload, dict):
        raise InvalidScan("Body must be a JSON object")
    number = str(payload.get("trackingNumber") or "")
    if not TRACKING_NUMBER.match(number):
        raise InvalidScan("Invalid tracking number")
    scan_id = str(payload.get("scanId") or "")
    if scan_id and not SCAN_ID.match(scan_id):
        raise InvalidScan("Invalid scan id")
    return Scan(
        received_at=received_at or datetime.now(),
        scanned_at=_clean(payload.get("scannedAt")),
        tracking_number=number,
        carrier=_clean(payload.get("carrier")),
        device=_clean(payload.get("device")),
        barcode_format=_clean(payload.get("barcodeFormat")),
        scan_id=scan_id,
    )


class ScanStore:
    """Append-only CSV store. Thread-safe; the HTTP server calls it from worker threads."""

    def __init__(self, path: Path, recent_limit: int = 200) -> None:
        self._lock = threading.Lock()
        self._recent: deque[Scan] = deque(maxlen=recent_limit)
        self._known_ids: set[str] = set()
        self.path = Path(path)
        self._load()

    def change_path(self, path: Path) -> None:
        with self._lock:
            self.path = Path(path)
            self._recent.clear()
            self._known_ids.clear()
            self._load()

    def recent(self) -> list[Scan]:
        """Newest first."""
        with self._lock:
            return list(reversed(self._recent))

    def add(self, scan: Scan) -> bool:
        """Store the scan. Returns False if this scan id was already received."""
        with self._lock:
            if scan.scan_id and scan.scan_id in self._known_ids:
                return False
            try:
                self._append(scan)
            except OSError as exc:
                raise StoreUnavailable(f"Cannot write {self.path.name}: {exc.strerror or exc}") from exc
            if scan.scan_id:
                self._known_ids.add(scan.scan_id)
            self._recent.append(scan)
            return True

    def _append(self, scan: Scan) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        is_new = not self.path.exists() or self.path.stat().st_size == 0
        # A BOM at the start of a new file lets Excel detect UTF-8 (umlauts in device names).
        encoding = "utf-8-sig" if is_new else "utf-8"
        with self.path.open("a", encoding=encoding, newline="") as f:
            writer = csv.writer(f, delimiter=";", quoting=csv.QUOTE_ALL)
            if is_new:
                writer.writerow(COLUMNS)
            writer.writerow(scan.row())

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            with self.path.open(encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f, delimiter=";"):
                    scan_id = row.get("ScanId") or ""
                    if scan_id:
                        self._known_ids.add(scan_id)
                    self._recent.append(_scan_from_row(row))
        except (OSError, csv.Error, ValueError) as exc:
            log.warning("Could not read %s: %s", self.path, exc)


def _scan_from_row(row: dict[str, str]) -> Scan:
    try:
        received = datetime.strptime(row.get("ReceivedAt") or "", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        received = datetime.min
    return Scan(
        received_at=received,
        scanned_at=row.get("ScannedAt") or "",
        tracking_number=row.get("TrackingNumber") or "",
        carrier=row.get("Carrier") or "",
        device=row.get("Device") or "",
        barcode_format=row.get("BarcodeFormat") or "",
        scan_id=row.get("ScanId") or "",
    )
