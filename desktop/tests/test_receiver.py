"""End-to-end tests of the HTTP protocol the Android app uses, plus CSV storage."""

from __future__ import annotations

import csv
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gtrack.api import Api  # noqa: E402
from gtrack.config import Config, ConfigUnreadable, load_config, save_config  # noqa: E402
from gtrack.database import DemoOrderRepository  # noqa: E402
from gtrack.orders import OrderService  # noqa: E402
from gtrack.pairing import pairing_uri  # noqa: E402
from gtrack.server import ReceiverServer  # noqa: E402
from gtrack.store import InvalidScan, ScanStore, StoreUnavailable, scan_from_payload  # noqa: E402
from gtrack.users import UserDirectory  # noqa: E402

TOKEN = "abc123"


class RecordingEvents:
    """Same contract as QtApiEvents, without Qt."""

    def __init__(self) -> None:
        self.pings: list[str] = []
        self.scans: list = []
        self.order_changes: list[str] = []

    def scan_received(self, scan, client):
        self.scans.append(scan)

    def pinged(self, client):
        self.pings.append(client)

    def order_changed(self, text):
        self.order_changes.append(text)

    def assignment_lost(self, text):
        self.order_changes.append(f"LOST {text}")


def make_api(tmp_path, dry_run=True, repository=None, watchdog=None, **config):
    cfg = Config(token=TOKEN, **config)
    store = ScanStore(tmp_path / "TrackingNumbers.csv")
    orders = OrderService(repository or DemoOrderRepository(), dry_run=dry_run, lookback_days=14)
    users = UserDirectory(cfg, lambda: None)
    events = RecordingEvents()
    api = Api(cfg, store, orders, users, events, default_host=lambda: "10.0.0.5", watchdog=watchdog)
    return api, events


@pytest.fixture
def receiver(tmp_path):
    api, events = make_api(tmp_path)
    server = ReceiverServer(api)
    server.start(0)  # any free port
    yield f"http://127.0.0.1:{server.port}", events, api.store
    server.stop()


def request(url, method="GET", token=TOKEN, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if token is not None:
        req.add_header("X-Auth-Token", token)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def scan_body(number="1Z999AA10123456784", scan_id="5f0c-1"):
    return {
        "scanId": scan_id, "trackingNumber": number, "carrier": "UPS", "barcodeFormat": "CODE_128",
        "rawValue": number, "scannedAt": "2026-10-27T10:00:00Z", "device": "Pixel 7",
    }


def test_ping_needs_token(receiver):
    base, handler, _ = receiver
    assert request(base + "/ping")[0] == 200
    assert handler.pings == ["127.0.0.1"]
    assert request(base + "/ping", token="wrong")[0] == 401
    assert request(base + "/ping", token=None)[0] == 401


def test_scan_is_stored_once(receiver):
    base, _, store = receiver
    assert request(base + "/scan", "POST", body=scan_body()) == (200, {"status": "ok"})
    assert request(base + "/scan", "POST", body=scan_body()) == (200, {"status": "duplicate"})
    rows = list(csv.DictReader(store.path.open(encoding="utf-8-sig"), delimiter=";"))
    assert len(rows) == 1
    assert rows[0]["TrackingNumber"] == "1Z999AA10123456784"
    assert rows[0]["Device"] == "Pixel 7"


def test_invalid_requests(receiver):
    base, _, _ = receiver
    assert request(base + "/scan", "POST", body=scan_body(number="=cmd|x")) [0] == 400
    assert request(base + "/scan", "POST", body=["not", "an", "object"])[0] == 400
    assert request(base + "/nope")[0] == 404


def test_duplicates_survive_restart(tmp_path):
    path = tmp_path / "TrackingNumbers.csv"
    ScanStore(path).add(scan_from_payload(scan_body()))
    reopened = ScanStore(path)
    assert reopened.add(scan_from_payload(scan_body())) is False
    assert [s.tracking_number for s in reopened.recent()] == ["1Z999AA10123456784"]


def test_powershell_csv_is_continued(tmp_path):
    """CSV written by the old receiver (UTF-8 BOM, all fields quoted) keeps working."""
    path = tmp_path / "TrackingNumbers.csv"
    path.write_text(
        '"ReceivedAt";"ScannedAt";"TrackingNumber";"Carrier";"Device";"BarcodeFormat";"ScanId"\n'
        '"2026-10-27 09:00:00";"x";"OLD12345";"DHL";"Phone";"QR_CODE";"old-1"\n',
        encoding="utf-8-sig",
    )
    store = ScanStore(path)
    assert store.add(scan_from_payload(scan_body(scan_id="old-1"))) is False
    assert store.add(scan_from_payload(scan_body(scan_id="new-1"))) is True
    assert path.read_bytes().count(b"\xef\xbb\xbf") == 1  # no second BOM in the middle


def test_free_text_cannot_inject_formulas():
    scan = scan_from_payload({**scan_body(), "device": '=HYPERLINK("x");evil\n'})
    assert scan.device.startswith("'=")
    assert ";" not in scan.device and "\n" not in scan.device
    with pytest.raises(InvalidScan):
        scan_from_payload({**scan_body(), "scanId": "../../etc"})


def test_locked_csv_reports_unavailable(tmp_path):
    store = ScanStore(tmp_path)  # a directory can't be opened for appending
    with pytest.raises(StoreUnavailable):
        store.add(scan_from_payload(scan_body()))


def test_config_roundtrip_and_token(tmp_path, monkeypatch):
    monkeypatch.setattr("gtrack.config.LEGACY_TOKEN_FILE", tmp_path / "missing.txt")
    path = tmp_path / "config.json"
    config = load_config(path)
    assert len(config.token) == 24 and path.exists()
    config.port = 9000
    save_config(config, path)
    assert load_config(path) == Config(port=9000, token=config.token)


def test_broken_config_is_left_alone(tmp_path):
    path = tmp_path / "config.json"
    broken = '{"token": "abc", "mail_test_recipient": "a@example.com", "b@example.com",\n}'
    path.write_text(broken, encoding="utf-8")
    with pytest.raises(ConfigUnreadable):
        load_config(path)
    assert path.read_text(encoding="utf-8") == broken  # not replaced by defaults


def test_pairing_uri():
    uri = pairing_uri("192.168.1.20", 8765, "abc", "BUERO-PC 1")
    assert uri == "gtrack://pair?v=1&host=192.168.1.20&port=8765&token=abc&name=BUERO-PC+1"
