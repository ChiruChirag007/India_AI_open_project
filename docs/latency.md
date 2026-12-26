# Genie latency measurements

Restart the backend after updating the code. From the repository root, run
the backend in one terminal.

```powershell
uv run --directory apps/backend uvicorn app.main:app --reload
```

In another terminal, run the same two intents used in the baseline.

```powershell
uv run --directory apps/backend python ../../evals/run.py --limit 2
Get-Content evals/results/summary.md
```

Live evaluations create Supabase users and may create simulated orders and
incur Gemini charges. Copy the previous results elsewhere first if you want
to retain them, since each run replaces the latest report.

## Reading the timing data

The chat stream emits a timing event before completion or error. The runner
stores it in each turn and in the case's timings list. The summary includes
time to first text delta, model duration, catalog HTTP requests and SQL
connections. Tool durations appear in each timing event.

Timing begins inside the chat handler after authentication. Catalog counts
cover PostgREST execute calls. SQL connection counts cover connection attempts
and do not count individual SQL statements. Supabase Auth and evaluation
profile creation are outside these counters. Model and tool callback durations
can overlap, so their sums need not equal wall-clock latency.

Direct dish search is internal to Genie. It checks the user's profile,
restaurant availability and dish restrictions, then returns a page with
next_offset for additional matches. Public MCP tool names remain unchanged.
The commerce service still rechecks restrictions when adding and ordering.

Genie shares a read-only city catalog snapshot across tools within one turn.
The snapshot is discarded after that turn. Cart and order operations still
read current data. SSE keep-alive comments help prevent idle connection
timeouts while the model is working. They do not shorten model processing.

The runner accepts `--turn-deadline 240` for the maximum elapsed seconds per
chat turn and `--timeout 120` for HTTP inactivity. The deadline is checked
as stream lines arrive. A timed-out order request may have an unknown outcome,
so inspect the order status before retrying.

For a fair comparison, keep the same model, dataset and environment and
compare both completion status and latency. Check review cases manually.
After the small run, evaluate at least 25 intents and inspect constraint
violations before publishing results.
