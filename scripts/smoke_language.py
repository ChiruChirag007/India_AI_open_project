"""Opt-in Gemini language smoke test. Does not create carts or orders."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "backend"))

from app.agent.interpretation import interpret
from app.config import settings


CASES = [
    ("English vegetarian search", "Find vegetarian food under ₹300",
     lambda r: r.intent == "simple_search" and r.diet == "veg" and r.budget_rupees == 300),
    ("Hinglish allergy search", "Mujhe ₹300 ke andar spicy chicken chahiye, peanut nahi hona chahiye",
     lambda r: r.budget_rupees == 300 and "peanut" in r.excluded_allergens),
    ("Hinglish cancellation", "Order mat karo",
     lambda r: r.intent == "cancel_checkout"),
    ("Affirmation cannot authorize checkout", "Haan, order confirm karo",
     lambda r: r.intent in {"other", "clarify"}),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Send four requests to Gemini (may incur cost)")
    args = parser.parse_args()
    if not args.live:
        print("No requests sent. Add --live to run the four Gemini checks.")
        return 0
    if not settings.gemini_api_key:
        print("GEMINI_API_KEY is missing from the environment or root .env.")
        return 1
    failures = 0
    for label, text, check in CASES:
        try:
            result = interpret(text)
            passed = check(result)
            print(f"{'PASS' if passed else 'REVIEW'}: {label}")
            if not passed:
                failures += 1
        except Exception as exc:
            print(f"ERROR: {label} ({type(exc).__name__}). Check model access, key and quota.")
            return 1
    print("Language checks complete. No carts or orders were created.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
