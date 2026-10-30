"""Notice when the ERP overwrites a number the app just wrote.

The ERP saves the whole order form, including its (old) tracking field. If an order was open in the
ERP while the app assigned a number, saving it there removes the number again (seen 2026-10-29:
written 17:28:53, gone at 17:28:56). The app can't prevent that, so every assignment is re-read a
few times afterwards and reported if it has disappeared without an undo from the app.

Deliberately no automatic re-write: someone may have removed the number in the ERP on purpose,
and two systems overwriting each other would be worse than one clear warning.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from .orders import OrderService

log = logging.getLogger(__name__)

# Seconds after the assignment at which it is re-read; after the last check it's considered safe.
CHECK_AFTER_S = (60, 5 * 60, 15 * 60)
TICK_S = 20


@dataclass
class _Watch:
    order_number: str
    tracking_number: str
    actor: str
    assigned_at: float
    checks_done: int = 0
    next_check_at: float = field(init=False)

    def __post_init__(self) -> None:
        self.next_check_at = self.assigned_at + CHECK_AFTER_S[0]


class AssignmentWatchdog:
    """Thread-safe. `tick()` does the due checks; `start()` runs it in a background thread."""

    def __init__(self, orders: OrderService, on_lost: Callable[[str, str, str], None],
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._orders = orders
        self._on_lost = on_lost  # (order number, tracking number, actor)
        self._clock = clock
        self._lock = threading.Lock()
        self._watches: dict[tuple[str, str], _Watch] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def watch(self, order_number: str, tracking_number: str, actor: str) -> None:
        with self._lock:
            self._watches[(order_number, tracking_number)] = _Watch(
                order_number, tracking_number, actor, self._clock())
        log.info("Watchdog: watching %s in order %s (checks after %s s)", tracking_number, order_number,
                 ", ".join(str(s) for s in CHECK_AFTER_S))

    def cancel(self, order_number: str, tracking_number: str) -> None:
        """The app removed the number itself (undo): its absence is expected."""
        with self._lock:
            self._watches.pop((order_number, tracking_number), None)

    @property
    def watching(self) -> int:
        with self._lock:
            return len(self._watches)

    def tick(self) -> None:
        now = self._clock()
        with self._lock:
            due = [w for w in self._watches.values() if w.next_check_at <= now]
        if not due:
            return
        try:
            status = self._orders.check([(w.order_number, w.tracking_number) for w in due])
        except Exception as exc:  # database briefly unreachable: try again next tick
            log.warning("Watchdog check failed: %s", exc)
            return

        lost = []
        with self._lock:
            for w in due:
                key = (w.order_number, w.tracking_number)
                if key not in self._watches:  # cancelled meanwhile (undo)
                    continue
                result = status.get(key, "unknown")
                if result == "missing":
                    del self._watches[key]
                    lost.append(w)
                    continue
                w.checks_done += 1
                # Logged so it's visible that the watchdog runs (gtrack.log).
                log.info("Watchdog: %s still in order %s (%s, check %d of %d)", w.tracking_number,
                         w.order_number, result, w.checks_done, len(CHECK_AFTER_S))
                if w.checks_done >= len(CHECK_AFTER_S):
                    del self._watches[key]  # still there after the last check: safe
                else:
                    w.next_check_at = w.assigned_at + CHECK_AFTER_S[w.checks_done]
        for w in lost:
            log.warning("Number %s disappeared from order %s (assigned by %s): overwritten in the ERP?",
                        w.tracking_number, w.order_number, w.actor)
            self._on_lost(w.order_number, w.tracking_number, w.actor)

    def start(self) -> None:
        if self._thread:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="gtrack-watchdog", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(TICK_S):
            self.tick()
