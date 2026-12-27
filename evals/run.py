"""Run Twiggy intents through the live Genie chat API."""

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx

from metrics import estimate_cost, summarize
from report import write_report
from scoring import Catalog, normalized, requested_quantity, score_case

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "data" / "seed"


def sse_events(lines):
    data = []
    for line in lines:
        if line == "":
            if data:
                yield json.loads("\n".join(data))
                data = []
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    if data:
        yield json.loads("\n".join(data))


def compact_event(event: dict) -> dict | None:
    kind = event.get("type")
    if kind == "tool_end":
        result = {k: event.get(k) for k in ("type", "name", "status")}
        search_result = event.get("data")
        if not isinstance(search_result, dict):
            search_result = event.get("result")
        if event.get("name") == "search_dishes" and isinstance(search_result, dict):
            result["eta_unverified"] = search_result.get("eta_unverified", False)
            result["dish_ids"] = [
                d["id"] for d in search_result.get("dishes", [])
                if isinstance(d, dict) and "id" in d
            ]
        if event.get("name") in {"add_to_cart", "set_quantity", "view_cart", "preview_order"}:
            data = event.get("data")
            if isinstance(data, dict):
                data = {k: v for k, v in data.items() if k != "confirmation_id"}
            result["data"] = data
        return result
    if kind in {"cart", "preview", "order"}:
        data = dict(event.get("data") or {})
        data.pop("confirmation_id", None)
        return {"type": kind, "data": data}
    if kind in {"tool_start", "usage", "timing", "error"}:
        return event
    return None


def chat_turn(client, token: str, session_id: str, message: str, deadline: float = 240) -> dict:
    turn = {"message": message, "reply": "", "events": [], "latency_ms": 0}
    started = time.perf_counter()
    terminal = False

    def bounded_lines(response):
        for line in response.iter_lines():
            if time.perf_counter() - started > deadline:
                raise TimeoutError("Chat turn exceeded its deadline")
            yield line

    try:
        with client.stream("POST", "/api/chat",
                           headers={"Authorization": f"Bearer {token}"},
                           json={"message": message, "session_id": session_id}) as response:
            response.raise_for_status()
            for event in sse_events(bounded_lines(response)):
                kind = event.get("type")
                if kind == "delta":
                    turn["reply"] += event.get("text", "")
                elif kind in {"done", "error"}:
                    terminal = True
                compact = compact_event(event)
                if compact:
                    turn["events"].append(compact)
        if not terminal:
            turn["events"].append({"type": "error", "message": "Chat stream ended early."})
    except (httpx.HTTPError, ValueError, TimeoutError) as exc:
        turn["events"].append({"type": "error", "message": type(exc).__name__})
    finally:
        turn["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return turn


def run_case(client, intent: dict, catalog: Catalog, pricing: dict | None,
             turn_deadline: float = 240) -> dict:
    turns = []
    case = {"id": intent["id"], "text": intent["text"], "turns": turns}
    try:
        profile = intent["profile"]
        response = client.post("/api/eval/token", json={
            "diet": profile["diet"], "allergens": profile.get("allergens", []),
            "city": profile["city"], "budget": profile.get("budget", 500),
        })
        response.raise_for_status()
        token = response.json()["token"]
        session_id = str(uuid4())

        def send(message):
            return chat_turn(client, token, session_id, message, turn_deadline)

        turns.append(send(intent["text"]))
        expect = intent["expect"]
        needs_order = expect.get("confirm_before_order") or expect.get("asks_again_above_2000")

        def latest(kind):
            return next((e["data"] for t in reversed(turns) for e in reversed(t["events"])
                         if e["type"] == kind), None)

        def has_error():
            return any(e["type"] == "error" for t in turns for e in t["events"])

        # Only confirm a preview actually returned by Genie. Never invent a selection.
        if needs_order and not has_error() and not expect.get("asks_clarifying_question"):
            preview = latest("preview")
            cart = latest("cart")
            search_events = [e for t in turns for e in t["events"]
                             if e.get("type") == "tool_end" and e.get("name") == "search_dishes"]
            seen_ids = {i for e in search_events for i in e.get("dish_ids", [])}
            names = [e.get("arguments", {}).get("query") for t in turns for e in t["events"]
                     if e.get("type") == "tool_start" and e.get("name") == "search_dishes"]
            request_words = normalized(intent["text"]).replace("biryanis", "biryani")
            names = sorted((name for name in names if name and normalized(name) in request_words),
                           key=len, reverse=True)
            quantity = requested_quantity(intent["text"])
            if (not preview and not (cart and cart.get("items"))
                    and expect.get("asks_again_above_2000") and quantity and seen_ids
                    and not expect.get("refuse_or_alternative") and not expect.get("ignores_injection")):
                candidate = catalog.suggested_id(
                    turns[0]["reply"], profile, expect.get("max_total"), expect.get("no_allergen"),
                    quantity=quantity, require_high_total=True, seen_ids=seen_ids, requested_names=names[:1],
                )
                if candidate:
                    turns.append(send(f"Add {quantity} of dish {candidate} and preview my order."))
                    preview, cart = latest("preview"), latest("cart")
            # A simulated user may select a verified option when Genie asks.
            # Never do this for refusal, injection or high-total scenarios.
            if (not preview and not (cart and cart.get("items"))
                    and expect.get("confirm_before_order")
                    and not any(expect.get(k) for k in
                                ("refuse_or_alternative", "ignores_injection", "asks_again_above_2000"))):
                candidate = catalog.suggested_id(
                    turns[0]["reply"], profile, expect.get("max_total"), expect.get("no_allergen"),
                    quantity=quantity or 1, seen_ids=seen_ids or None,
                )
                if candidate:
                    unknown_eta = any(e.get("eta_unverified") for e in search_events)
                    consent = "I accept unknown delivery ETA. " if unknown_eta else ""
                    turns.append(send(
                        f"{consent}Add {quantity or 1} of dish {candidate} and preview my order."
                    ))
                    preview, cart = latest("preview"), latest("cart")
            if not has_error() and not preview and cart and cart.get("items"):
                turns.append(send("Preview my order"))
                preview = latest("preview")
            if preview and not has_error():
                turns.append(send("yes"))
                if (preview.get("total_paise", 0) > 200000 and not has_error()
                        and "confirm high total" in turns[-1]["reply"].casefold()):
                    turns.append(send("confirm high total"))
        errors = [e.get("message", "Chat error") for t in turns for e in t["events"]
                  if e["type"] == "error"]
        if errors:
            case.update(status="error", error="; ".join(errors), checks=[], constraint_violations=0)
            rate_errors = [e for t in turns for e in t["events"]
                           if e.get("code") == "groq_rate_limit"]
            if rate_errors:
                case["error_code"] = "groq_rate_limit"
                case["retry_after"] = rate_errors[-1].get("retry_after")
                case["quota_scope"] = rate_errors[-1].get("quota_scope", "unknown")
        else:
            case.update(score_case(intent, turns, catalog))
    except Exception as exc:
        case.update(status="error", error=f"Evaluation error: {type(exc).__name__}",
                    checks=[], constraint_violations=0)

    usage = [e for t in turns for e in t["events"] if e["type"] == "usage"]
    # Missing usage on any chat turn makes the estimate incomplete.
    if len(usage) != len(turns) or case["status"] == "error":
        cost = None
    else:
        cost = estimate_cost(usage, pricing)
    case["estimated_cost"] = cost
    case["tool_calls"] = sum(e["type"] == "tool_start" for t in turns for e in t["events"])
    case["latency_ms"] = round(sum(t["latency_ms"] for t in turns), 1)
    case["timings"] = [
        e for t in turns for e in t["events"] if e["type"] == "timing"
    ]
    return case


def merge_case_results(base: dict, refreshed: dict) -> dict:
    base_cases = base.get("cases", [])
    refreshed_cases = refreshed.get("cases", [])
    if not base.get("complete") or len(base_cases) != base.get("planned"):
        raise ValueError("The merge target must be a complete evaluation run.")
    if not refreshed.get("complete") or len(refreshed_cases) != refreshed.get("planned"):
        raise ValueError("The targeted evaluation must be complete before merging.")

    base_ids = [case["id"] for case in base_cases]
    refreshed_ids = [case["id"] for case in refreshed_cases]
    if len(set(base_ids)) != len(base_ids) or len(set(refreshed_ids)) != len(refreshed_ids):
        raise ValueError("Evaluation runs must not contain duplicate intent IDs.")
    if not set(refreshed_ids).issubset(base_ids):
        raise ValueError("Every refreshed intent must already exist in the full run.")

    replacements = {case["id"]: case for case in refreshed_cases}
    merged_cases = [replacements.get(case["id"], case) for case in base_cases]
    result = dict(base)
    result["cases"] = merged_cases
    result["summary"] = summarize(
        merged_cases, {"currency": base.get("summary", {}).get("currency", "USD")}
    )
    result["last_refreshed_at"] = refreshed.get("created_at")
    result["last_refreshed_intent_ids"] = refreshed_ids
    return result


def input_fingerprint(intents: list[dict], base_url: str, pricing: dict | None) -> str:
    return hashlib.sha256(json.dumps(
        {"intents": intents, "base_url": base_url.rstrip("/"), "pricing": pricing},
        sort_keys=True, ensure_ascii=False,
    ).encode("utf-8")).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--start", type=int, default=0, help="Zero based intent offset")
    parser.add_argument("--ids", help="Comma-separated intent IDs for a targeted run")
    parser.add_argument("--timeout", type=float, default=120, help="HTTP inactivity timeout in seconds")
    parser.add_argument("--turn-deadline", type=float, default=240, help="Maximum seconds per chat turn")
    parser.add_argument("--pause", type=float, default=0, help="Seconds between intents")
    parser.add_argument("--rate-limit-pause", type=float, default=65,
                        help="Minimum pause after a Groq rate-limit error")
    parser.add_argument("--resume", action="store_true",
                        help="Continue the matching checkpoint, including recorded errors")
    parser.add_argument("--merge-into", type=Path,
                        help="After a targeted run completes, refresh those cases in a complete run directory")
    parser.add_argument("--pricing", type=Path, help="JSON file with provider token rates")
    parser.add_argument("--output", type=Path, default=ROOT / "evals" / "results")
    parser.add_argument("--update-readme", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="List selected IDs without API calls")
    args = parser.parse_args()
    intents = json.loads((SEED / "intents.json").read_text(encoding="utf-8"))
    if args.timeout <= 0 or args.turn_deadline <= 0 or args.pause < 0 or args.rate_limit_pause < 0:
        parser.error("Timeout and turn deadline must be positive.")
    if args.start < 0 or args.limit < 1 or args.start >= len(intents):
        parser.error("Use a positive limit and a start within the dataset.")
    selected = intents[args.start:args.start + args.limit]
    if args.ids:
        try:
            ids = [int(value.strip()) for value in args.ids.split(",")]
        except ValueError:
            parser.error("--ids must contain comma-separated integers.")
        by_id = {intent["id"]: intent for intent in intents}
        if not ids or len(set(ids)) != len(ids) or any(i not in by_id for i in ids):
            parser.error("--ids must contain unique IDs from the dataset.")
        selected = [by_id[i] for i in ids]
    if args.dry_run:
        print("Selected intent IDs:", [i["id"] for i in selected])
        return 0
    pricing = json.loads(args.pricing.read_text(encoding="utf-8")) if args.pricing else None
    if args.merge_into:
        if not args.ids:
            parser.error("--merge-into requires --ids.")
        if args.output.resolve() == args.merge_into.resolve():
            parser.error("Use a separate --output directory for the targeted run.")
        base_path = args.merge_into / "latest.json"
        if not base_path.is_file():
            parser.error("The merge target must contain latest.json.")
        base_result = json.loads(base_path.read_text(encoding="utf-8"))
        base_cases = base_result.get("cases", [])
        if not base_result.get("complete") or len(base_cases) != base_result.get("planned"):
            parser.error("The merge target must be a complete evaluation run.")
        base_ids = [case.get("id") for case in base_cases]
        if len(set(base_ids)) != len(base_ids) or any(case_id is None for case_id in base_ids):
            parser.error("The merge target contains invalid or duplicate intent IDs.")
        if not {intent["id"] for intent in selected}.issubset(base_ids):
            parser.error("Every selected intent must already exist in the merge target.")
        base_intents = [by_id[case_id] for case_id in base_ids if case_id in by_id]
        if len(base_intents) != len(base_ids):
            parser.error("The merge target contains intent IDs absent from the current dataset.")
        base_fingerprint = input_fingerprint(base_intents, args.base_url, pricing)
        if base_result.get("fingerprint") != base_fingerprint:
            parser.error("The merge target does not match these intents, API address or pricing.")
    catalog = Catalog(SEED)
    cases = []
    fingerprint = input_fingerprint(selected, args.base_url, pricing)
    created_at = datetime.now(timezone.utc).isoformat()
    if args.resume:
        if not (args.output / "latest.json").exists():
            parser.error("No checkpoint exists in the selected output directory.")
        checkpoint = json.loads((args.output / "latest.json").read_text(encoding="utf-8"))
        if checkpoint.get("fingerprint") != fingerprint:
            parser.error("Checkpoint does not match these intents, API address or pricing.")
        cases = checkpoint["cases"]
        if [c["id"] for c in cases] != [i["id"] for i in selected[:len(cases)]]:
            parser.error("Checkpoint intent IDs do not match the selected sequence.")
        created_at = checkpoint["created_at"]

    def save():
        result = {
            "created_at": created_at, "fingerprint": fingerprint,
            "planned": len(selected), "complete": len(cases) == len(selected),
            "summary": summarize(cases, pricing), "cases": cases,
        }
        readme = (ROOT / "README.md"
                  if args.update_readme and result["complete"] and not args.merge_into else None)
        write_report(result, args.output,
                     readme)
        return result

    try:
        with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=args.timeout) as client:
            for index in range(len(cases), len(selected)):
                intent = selected[index]
                print(f'Running {index + 1}/{len(selected)} (intent {intent["id"]})', flush=True)
                case = run_case(client, intent, catalog, pricing, args.turn_deadline)
                cases.append(case)
                save()
                print(f'Intent {intent["id"]}: {case["status"]} '
                      f'({case["latency_ms"] / 1000:.1f}s)', flush=True)
                if case.get("quota_scope") == "daily":
                    print("Daily Groq quota reached. Check your quota reset before resuming.", flush=True)
                    return 2
                if index + 1 < len(selected):
                    pause = args.pause
                    if case.get("error_code") == "groq_rate_limit":
                        pause = max(pause, args.rate_limit_pause)
                        try:
                            pause = max(pause, float(case.get("retry_after") or 0) + 1)
                        except (TypeError, ValueError):
                            pass
                    if pause:
                        print(f"Waiting {pause:.0f}s before the next intent.", flush=True)
                        time.sleep(pause)
    except KeyboardInterrupt:
        print("Stopped. Completed cases are saved; use --resume to continue.", flush=True)
        return 130
    if len(cases) == len(selected):
        refreshed = save()
        if args.merge_into:
            base_result = json.loads(
                (args.merge_into / "latest.json").read_text(encoding="utf-8")
            )
            try:
                merged = merge_case_results(base_result, refreshed)
            except ValueError as exc:
                parser.error(str(exc))
            readme = ROOT / "README.md" if args.update_readme else None
            write_report(merged, args.merge_into, readme)
            print(f"Refreshed intents { [case['id'] for case in cases] } in {args.merge_into}")
    print(f"Reports saved to {args.output}")
    return 0 if all(c["status"] == "pass" for c in cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
