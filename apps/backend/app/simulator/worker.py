"""Advance simulated orders independently of tracking requests."""

import argparse
import time

from app.commerce import service


def advance_pending_orders() -> int:
    # Each order is advanced in its own transaction by the commerce service.
    with service.connect() as db:
        pending = db.execute(
            """select id, user_id from public.orders
               where status in ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY')
               order by created_at"""
        ).fetchall()
    for order in pending:
        service.track_order(order["user_id"], order["id"])
    return len(pending)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=10)
    args = parser.parse_args()
    if args.interval < 1:
        parser.error("--interval must be positive")
    try:
        while True:
            count = advance_pending_orders()
            print(f"Checked {count} pending orders", flush=True)
            if args.once:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("Simulator stopped.")


if __name__ == "__main__":
    main()
