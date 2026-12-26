"""Import the supplied menu data into Supabase. Use --dry-run to validate only."""

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from inspect_data import inspect_seed_data

SEED = ROOT / "data" / "seed"
BATCH_SIZE = 200


def load_rows(filename: str) -> list[dict]:
    return json.loads((SEED / filename).read_text(encoding="utf-8"), parse_float=Decimal)


def prepare_rows() -> tuple[list[dict], list[dict]]:
    inspect_seed_data()
    restaurants = load_rows("restaurants.json")
    dishes = load_rows("dishes.json")
    restaurant_ids = {r["id"] for r in restaurants}
    if len(restaurant_ids) != len(restaurants):
        raise ValueError("Duplicate restaurant IDs")
    if len({d["id"] for d in dishes}) != len(dishes):
        raise ValueError("Duplicate dish IDs")
    if any(d["restaurant_id"] not in restaurant_ids for d in dishes):
        raise ValueError("A dish references an unknown restaurant")

    restaurant_rows = [
        {**r, "lat": float(r["lat"]), "lng": float(r["lng"]),
         "rating": float(r["rating"]), "description": r.get("description") or ""}
        for r in restaurants
    ]
    dish_rows = []
    for dish in dishes:
        row = dict(dish)
        paise = Decimal(row.pop("price")) * 100
        if paise != paise.to_integral_value() or paise < 0:
            raise ValueError(f"Invalid price for {row['id']}")
        row["price_paise"] = int(paise)
        row["rating"] = float(row["rating"])
        # Preserve null (unknown) separately from an empty source list.
        row["allergens"] = (
            None if row.get("allergens") is None
            else [a.strip().lower() for a in row["allergens"] if a.strip()]
        )
        dish_rows.append(row)
    return restaurant_rows, dish_rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    restaurants, dishes = prepare_rows()
    print(f"Validated {len(restaurants)} restaurants and {len(dishes)} dishes")
    if args.dry_run:
        return

    from supabase import create_client
    from apps.backend.app.config import settings

    key = settings.supabase_service_role_key
    if not settings.supabase_url or not key:
        raise SystemExit("Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in the root .env file.")
    client = create_client(settings.supabase_url, key.get_secret_value())
    for table, rows in (("restaurants", restaurants), ("dishes", dishes)):
        for start in range(0, len(rows), BATCH_SIZE):
            client.table(table).upsert(rows[start:start + BATCH_SIZE], on_conflict="id").execute()
        print(f"{table}: {len(rows)} rows processed")


if __name__ == "__main__":
    main()
