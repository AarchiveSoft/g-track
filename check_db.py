"""Read-only check of the order queries against the real database. Writes nothing.

Usage:
    .venv\\Scripts\\python check_db.py "DSN=a3" aaron.hafner [order number] [tracking number]
    .venv\\Scripts\\python check_db.py "DSN=a3" location:2      (orders of stock location 2)

Prints the tracking column width, users seen in the last 180 days and the recent orders (last 7 days)
of the user or stock location. With an order number it also shows what assigning a tracking number
would write (dry run).
"""

from __future__ import annotations

import logging
import sys

from gtrack.database import SqlAnywhereOrderRepository
from gtrack.orders import OrderService

LOOKBACK_DAYS = 7


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    connection, scope = sys.argv[1], sys.argv[2]
    service = OrderService(SqlAnywhereOrderRepository(connection), dry_run=True, lookback_days=LOOKBACK_DAYS)

    print(f"Tracking column width: {service.max_length() or 'unknown'}")
    print(f"Users (last 180 days): {', '.join(service.recent_users()) or '-'}")

    kind, _, value = scope.partition(":")
    if kind == "location":
        orders = service.recent_orders(location=value)
    else:
        orders = service.recent_orders(user=scope)
    print(f"\n{len(orders)} orders for {scope} (last {LOOKBACK_DAYS} days):")
    for o in orders[:40]:
        numbers = ", ".join(o.tracking_numbers) or "-"
        print(f"  {o.order_number:>10}  {o.document_date} {o.document_type:<13}  {o.first_name} {o.last_name}, {o.zip_code}"
              f"  [{o.shipping}]  Lagerort {'+'.join(o.locations) or '?'}  tracking: {numbers}")

    if len(sys.argv) >= 4:
        order_number = sys.argv[3]
        number = sys.argv[4] if len(sys.argv) >= 5 else "1Z999AA10123456784"
        print()
        result = service.assign(order_number, number, actor=scope)
        print(f"Result: {result.status}, numbers afterwards: {result.tracking_numbers}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
