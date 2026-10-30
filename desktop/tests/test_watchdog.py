"""Watchdog and /check: noticing numbers the ERP overwrote after the app wrote them."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gtrack.database import DemoOrderRepository  # noqa: E402
from gtrack.orders import OrderService  # noqa: E402
from gtrack.watchdog import CHECK_AFTER_S, AssignmentWatchdog  # noqa: E402
from test_receiver import TOKEN, make_api  # noqa: E402

UPS = "1Z999AA10123456784"


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def setup(tmp_path):
    repo = DemoOrderRepository()
    clock = FakeClock()
    lost = []
    service = OrderService(repo, dry_run=False, lookback_days=14)
    watchdog = AssignmentWatchdog(service, on_lost=lambda *args: lost.append(args), clock=clock)
    api, events = make_api(tmp_path, dry_run=False, repository=repo, watchdog=watchdog)
    api.orders = service  # same service the watchdog uses
    return api, repo, watchdog, clock, lost


def call(api, path, body):
    return api.handle("POST", path, {}, TOKEN, json.dumps(body).encode(), "10.0.0.9", "")


def test_overwritten_number_is_reported(tmp_path):
    api, repo, watchdog, clock, lost = setup(tmp_path)
    call(api, "/assign", {"orderNumber": "240500", "trackingNumber": UPS})
    assert watchdog.watching == 1

    repo.simulate_erp_save("240500", "")  # order was open in the ERP and got saved
    clock.now += CHECK_AFTER_S[0]
    watchdog.tick()
    assert lost == [("240500", UPS, "PC-Token")]
    assert watchdog.watching == 0


def test_number_still_there_stops_watching_after_last_check(tmp_path):
    api, repo, watchdog, clock, lost = setup(tmp_path)
    call(api, "/assign", {"orderNumber": "240500", "trackingNumber": UPS})
    for delay in CHECK_AFTER_S:
        clock.now = 1000.0 + delay
        watchdog.tick()
    assert lost == [] and watchdog.watching == 0


def test_nothing_checked_before_it_is_due(tmp_path):
    api, repo, watchdog, clock, lost = setup(tmp_path)
    call(api, "/assign", {"orderNumber": "240500", "trackingNumber": UPS})
    repo.simulate_erp_save("240500", "")
    clock.now += CHECK_AFTER_S[0] - 1
    watchdog.tick()
    assert lost == [] and watchdog.watching == 1


def test_undo_in_the_app_is_not_reported(tmp_path):
    api, repo, watchdog, clock, lost = setup(tmp_path)
    call(api, "/assign", {"orderNumber": "240500", "trackingNumber": UPS})
    call(api, "/unassign", {"orderNumber": "240500", "trackingNumber": UPS})
    clock.now += CHECK_AFTER_S[-1]
    watchdog.tick()
    assert lost == [] and watchdog.watching == 0


def test_dry_run_is_not_watched(tmp_path):
    repo = DemoOrderRepository()
    service = OrderService(repo, dry_run=True, lookback_days=14)
    watchdog = AssignmentWatchdog(service, on_lost=lambda *a: None, clock=FakeClock())
    api, _ = make_api(tmp_path, dry_run=True, repository=repo, watchdog=watchdog)
    call(api, "/assign", {"orderNumber": "240500", "trackingNumber": UPS})
    assert watchdog.watching == 0


def test_database_error_retries_next_tick(tmp_path):
    api, repo, watchdog, clock, lost = setup(tmp_path)
    call(api, "/assign", {"orderNumber": "240500", "trackingNumber": UPS})
    original = repo.tracking_cells
    repo.tracking_cells = lambda numbers: (_ for _ in ()).throw(OSError("db down"))
    clock.now += CHECK_AFTER_S[0]
    watchdog.tick()
    assert watchdog.watching == 1  # kept, not dropped
    repo.tracking_cells = original
    repo.simulate_erp_save("240500", "")
    watchdog.tick()
    assert len(lost) == 1


def test_check_endpoint(tmp_path):
    api, repo, *_ = setup(tmp_path)
    call(api, "/assign", {"orderNumber": "240500", "trackingNumber": UPS})
    call(api, "/assign", {"orderNumber": "240501", "trackingNumber": "06085106201938"})
    repo.simulate_erp_save("240501", "")
    body = call(api, "/check", {"items": [
        {"orderNumber": "240500", "trackingNumber": UPS},
        {"orderNumber": "240501", "trackingNumber": "06085106201938"},
        {"orderNumber": "999999", "trackingNumber": UPS},
        {"orderNumber": "x'; drop", "trackingNumber": UPS},  # invalid: skipped
    ]}).body
    assert [r["status"] for r in body["results"]] == ["present", "missing", "unknown"]


def test_check_endpoint_handles_bad_input(tmp_path):
    api, *_ = setup(tmp_path)
    assert call(api, "/check", {"items": "nope"}).body["results"] == []
    assert call(api, "/check", {}).body["results"] == []
