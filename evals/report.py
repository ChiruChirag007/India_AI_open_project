"""Write machine readable results and a Markdown report."""

import json
from pathlib import Path

START = "<!-- DAY5_RESULTS_START -->"
END = "<!-- DAY5_RESULTS_END -->"


def render_summary(result: dict) -> str:
    s = result["summary"]
    cost = (f'{s["currency"]} {s["estimated_cost"]:.6f}'
            if s["estimated_cost"] is not None else "Unavailable")
    first_delta = (f'{s["average_first_delta_ms"]:.0f} ms'
                   if s.get("average_first_delta_ms") is not None else "Unavailable")
    model_duration = (f'{s["model_duration_ms"]:.0f} ms'
                      if s.get("model_duration_ms") is not None else "Unavailable")
    lines = [
        "## Evaluation results",
        "",
        f'Run at {result["created_at"]}',
    ]
    if result.get("last_refreshed_at"):
        ids = ", ".join(str(intent_id) for intent_id in result["last_refreshed_intent_ids"])
        lines.append(f"Refreshed intents {ids} at {result['last_refreshed_at']}.")
    if result.get("cost_recalculated_at"):
        lines.append(
            f"Cost recalculated offline at {result['cost_recalculated_at']} from saved usage."
        )
    lines.extend([
        "",
        f'Progress: {s["attempted"]} / {result.get("planned", s["attempted"])} intents recorded.',
        "",
        "| Metric | Measured result |",
        "|---|---:|",
        f'| Intents attempted | {s["attempted"]} |',
        f'| Task success | {s["success_rate"]:.1%} |',
        f'| Passed / failed / review / error | {s["passed"]} / {s["failed"]} / {s["needs_review"]} / {s["errors"]} |',
        f'| Constraint violations | {s["constraint_violations"]} |',
        f'| Average tool calls | {s["average_tool_calls"]:.2f} |',
        f'| Average chat latency | {s["average_latency_ms"]:.0f} ms |',
        f'| Average time to first delta per turn | {first_delta} |',
        f'| Total model duration | {model_duration} |',
        f'| Catalog HTTP requests | {s.get("catalog_http_requests", "Unavailable")} |',
        f'| SQL connections | {s.get("sql_connections", "Unavailable")} |',
        f'| Estimated model cost | {cost} |',
        f'| Cases with cost estimate | {s["priced_cases"]} / {s["attempted"]} |',
        f'| Groq rate-limit errors | {sum(c.get("error_code") == "groq_rate_limit" for c in result["cases"])} |',
        "",
        "Success uses all attempted intents as the denominator. Review cases require human assessment.",
        "Latency covers chat requests, including follow-up turns, and excludes profile creation.",
        "Cost is an estimate using configured token rates and available provider usage.",
        "Timing totals cover instrumented chat turns. Concurrent durations can overlap.",
        "",
        "### Per-intent results",
        "",
        "| Intent | Status | Chat latency | Tool calls | Model calls |",
        "|---|---|---:|---:|---:|",
    ])
    for case in result["cases"]:
        calls = sum(e.get("model_calls", 0) + sum(a.get("model_calls", 0) for a in e.get("auxiliary", [])) for turn in case.get("turns", [])
                    for e in turn.get("events", []) if e.get("type") == "usage")
        lines.append(f'| {case["id"]} | {case["status"]} | '
                     f'{case["latency_ms"] / 1000:.1f} s | {case["tool_calls"]} | {calls} |')
    lines.extend([
        "",
        "### Cases requiring attention",
        "",
    ])
    attention = [c for c in result["cases"] if c["status"] != "pass"]
    if not attention:
        lines.append("None in this run.")
    for case in attention:
        reasons = case.get("error") or "; ".join(
            f'{check["name"]}: {check["detail"]}'
            for check in case.get("checks", []) if check["status"] != "pass"
        )
        lines.append(f'- Intent {case["id"]} ({case["status"]}): {reasons}')
    return "\n".join(lines) + "\n"


def write_report(result: dict, output_dir: Path, readme: Path | None = None) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    summary = render_summary(result)
    def replace_text(path, content):
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(path)

    replace_text(output_dir / "latest.json",
        json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n"
    )
    replace_text(output_dir / "summary.md", summary)
    if readme is not None:
        text = readme.read_text(encoding="utf-8")
        block = f"{START}\n{summary}{END}"
        if START in text and END in text:
            before, rest = text.split(START, 1)
            _, after = rest.split(END, 1)
            text = before + block + after
        else:
            text = text.rstrip() + "\n\n" + block + "\n"
        readme.write_text(text, encoding="utf-8")
