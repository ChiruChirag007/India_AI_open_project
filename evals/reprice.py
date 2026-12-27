"""Recalculate evaluation costs from saved usage events without calling APIs."""

import argparse
import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from metrics import estimate_cost, summarize
from report import write_report

ROOT = Path(__file__).resolve().parents[1]


def reprice_result(result: dict, pricing: dict) -> dict:
    updated = deepcopy(result)
    cases = updated["cases"]
    for case in cases:
        turns = case.get("turns", [])
        usage = [
            event
            for turn in turns
            for event in turn.get("events", [])
            if event.get("type") == "usage"
        ]
        if case.get("status") == "error" or len(usage) != len(turns):
            case["estimated_cost"] = None
        else:
            case["estimated_cost"] = estimate_cost(usage, pricing)
    updated["summary"] = summarize(cases, pricing)
    updated["cost_recalculated_at"] = datetime.now(timezone.utc).isoformat()
    return updated


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True,
                        help="Directory containing the saved latest.json")
    parser.add_argument("--pricing", type=Path, required=True,
                        help="JSON file with verified per-model token rates")
    parser.add_argument("--update-readme", action="store_true")
    args = parser.parse_args()

    report_path = args.report / "latest.json"
    if not report_path.is_file():
        parser.error(f"No saved evaluation found at {report_path}.")
    if not args.pricing.is_file():
        parser.error(f"Pricing file not found: {args.pricing}.")

    result = json.loads(report_path.read_text(encoding="utf-8"))
    pricing = json.loads(args.pricing.read_text(encoding="utf-8"))
    if not isinstance(pricing.get("models"), dict):
        parser.error("Pricing JSON must contain a 'models' object.")

    updated = reprice_result(result, pricing)
    readme = ROOT / "README.md" if args.update_readme else None
    write_report(updated, args.report, readme)

    summary = updated["summary"]
    print(f"Repriced {summary['priced_cases']}/{summary['attempted']} cases from saved usage.")
    if summary["estimated_cost"] is None:
        print("Total remains unavailable; check rates and usage for every model used.")
    else:
        print(f"Estimated total: {summary['currency']} {summary['estimated_cost']:.6f}")
    print(f"Updated report: {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
