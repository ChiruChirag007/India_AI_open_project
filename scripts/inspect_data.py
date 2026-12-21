import json
from pathlib import Path
from typing import Any

SEED_DIRECTORY = Path(__file__).resolve().parents[1] / "data" / "seed"
EXPECTED_COUNTS = {
    "restaurants.json": 120,
    "dishes.json": 3000,
    "intents.json": 40,
}


def inspect_seed_data() -> dict[str, int]:
    counts: dict[str, int] = {}
    for filename, expected_count in EXPECTED_COUNTS.items():
        path = SEED_DIRECTORY / filename
        if not path.is_file():
            raise FileNotFoundError(f"Required seed file not found: {path}")

        with path.open(encoding="utf-8") as seed_file:
            records: Any = json.load(seed_file)

        if not isinstance(records, list):
            raise ValueError(f"{path} must contain a JSON array")
        if len(records) != expected_count:
            raise ValueError(
                f"{path} contains {len(records)} records; expected {expected_count}"
            )
        counts[filename] = len(records)

    return counts


def main() -> None:
    for filename, count in inspect_seed_data().items():
        print(f"{filename}: {count} records")


if __name__ == "__main__":
    main()
