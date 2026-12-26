"""Aggregate measured evaluation metrics. Prices are per million tokens."""

from statistics import mean


def estimate_cost(usage: list[dict], pricing: dict | None) -> float | None:
    usage = [entry for item in usage for entry in [item, *item.get("auxiliary", [])]]
    if not usage or any(not item.get("complete") for item in usage):
        return None
    total = 0.0
    for item in usage:
        if item.get("model_calls", 0) == 0:
            continue
        rates = (pricing or {}).get("models", {}).get(item.get("model"), {})
        input_rate = rates.get("input_per_million")
        output_rate = rates.get("output_per_million")
        cached_rate = rates.get("cached_input_per_million")
        incoming = item.get("input_tokens")
        outgoing = item.get("output_tokens")
        cached = item.get("cached_input_tokens") or 0
        if input_rate is None or output_rate is None or incoming is None or outgoing is None:
            return None
        if cached and cached_rate is None:
            return None
        if not 0 <= cached <= incoming:
            return None
        total += ((incoming - cached) * input_rate + cached * (cached_rate or 0)
                  + outgoing * output_rate) / 1_000_000
    return total


def summarize(cases: list[dict], pricing: dict | None = None) -> dict:
    count = len(cases)
    statuses = {status: sum(c["status"] == status for c in cases)
                for status in ("pass", "fail", "review", "error")}
    costs = [c.get("estimated_cost") for c in cases]
    known_costs = [cost for cost in costs if cost is not None]
    timings = [t for c in cases for t in c.get("timings", [])]
    first_deltas = [t["time_to_first_delta_ms"] for t in timings
                    if t.get("time_to_first_delta_ms") is not None]
    return {
        "attempted": count,
        "passed": statuses["pass"],
        "failed": statuses["fail"],
        "needs_review": statuses["review"],
        "errors": statuses["error"],
        "success_rate": statuses["pass"] / count if count else 0,
        "constraint_violations": sum(c.get("constraint_violations", 0) for c in cases),
        "average_tool_calls": mean(c["tool_calls"] for c in cases) if count else 0,
        "average_latency_ms": mean(c["latency_ms"] for c in cases) if count else 0,
        "timed_turns": len(timings),
        "average_first_delta_ms": mean(first_deltas) if first_deltas else None,
        "model_duration_ms": sum(t.get("model_duration_ms", 0) for t in timings) if timings else None,
        "catalog_http_requests": sum(t.get("catalog_http_requests", 0) for t in timings) if timings else None,
        "sql_connections": sum(t.get("sql_connections", 0) for t in timings) if timings else None,
        "estimated_cost": sum(known_costs) if count and len(known_costs) == count else None,
        "priced_cases": len(known_costs),
        "currency": (pricing or {}).get("currency", "USD"),
    }
