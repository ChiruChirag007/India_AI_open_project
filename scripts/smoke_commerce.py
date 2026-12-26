"""Exercise a dedicated test profile's cart and simulated order in Supabase."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "backend"))

from app.commerce import service
from app.commerce.domain import CommerceError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", required=True, help="Existing test profile UUID")
    parser.add_argument("--dish-id", required=True, help="Eligible dish in the test city")
    args = parser.parse_args()

    if service.get_cart(args.user_id)["items"]:
        raise SystemExit("Use a dedicated test profile with an empty cart.")
    summary = service.add_item(args.user_id, args.dish_id, 1)
    print("Cart:", summary)
    preview = service.create_preview(args.user_id)
    print("Preview:", preview)
    if input("Place this simulated order? Type yes: ").strip().lower() != "yes":
        service.set_quantity(args.user_id, args.dish_id, 0)
        print("Test item removed.")
        return
    high_confirm = False
    if preview["total_paise"] > 200000:
        high_confirm = input("Reconfirm total above ₹2,000? Type yes: ").strip().lower() == "yes"
        if not high_confirm:
            service.set_quantity(args.user_id, args.dish_id, 0)
            print("Test item removed.")
            return
    order = service.submit_order(
        args.user_id, preview["confirmation_id"],
        confirmed=True, high_total_reconfirmed=high_confirm,
    )
    print("Order:", order["id"], order["status"])
    print("Tracking:", service.track_order(args.user_id, order["id"])["status"])
    print("Cancellation:", service.cancel_order(args.user_id, order["id"])["status"])


if __name__ == "__main__":
    try:
        main()
    except CommerceError as exc:
        raise SystemExit(f"Commerce error: {exc}") from exc
