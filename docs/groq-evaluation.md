# Groq evaluation

Set these values in your local root `.env`. Keep the API key private.

```dotenv
GROQ_API_KEY=your-key
GROQ_MODEL=openai/gpt-oss-120b
GROQ_REASONING_EFFORT=low
GROQ_REQUESTS_PER_MINUTE=12
```

Check your actual model limits in the Groq console. Optionally set
`GROQ_TOKENS_PER_MINUTE` and `GROQ_TOKENS_PER_REQUEST_RESERVATION` to pace
requests using a conservative token estimate. The reservation should cover
input and generated tokens for a model request. This is an estimate and does
not enforce actual token usage. Other applications and backend processes share
your organization's quota and are outside this process's limiter.

The backend limits request frequency and disables SDK retries so a 429 is
reported promptly. A single intent can require several model requests.
Daily limits can require waiting until the quota resets. Lower the rate or
increase the pause if 429s continue.

From the project root, start the backend in one terminal.

```powershell
uv sync --all-packages --all-groups
uv run --directory apps/backend uvicorn app.main:app --reload
```

In another terminal, run intents 1 through 25 sequentially.

```powershell
uv run --directory apps/backend python ../../evals/run.py --start 0 --limit 25 --pause 65 --output ../../evals/results/groq-1-25
Get-Content evals/results/groq-1-25/summary.md
```

Each intent creates a Supabase evaluation user and may create a simulated
order. Gemini is not used by this backend. Groq calls may incur charges.
Reports are saved after each completed intent. If interrupted, check any
in-progress order before resuming. Resume with the same arguments and
`--resume`. Recorded failures are retained.

```powershell
uv run --directory apps/backend python ../../evals/run.py --start 0 --limit 25 --pause 65 --output ../../evals/results/groq-1-25 --resume
```

The output directory contains `summary.md` and `latest.json`. Add
`--update-readme` to publish a completed run's summary in the root README.
To estimate cost, pass `--pricing ../../evals/pricing.example.json` after
checking the example rates against your current provider pricing. Prices are
per million tokens and estimates require complete usage metadata.

Use one runner per output directory. Run with the same backend model when
resuming. Rate-limited cases are recorded as errors and the runner waits at
least `--rate-limit-pause` seconds before the next case. It does not
automatically replay an intent that may have changed a cart or placed an order.
If Groq identifies a daily quota limit, the runner stops after saving the
case. Check the quota reset before resuming.

## Targeted reruns

Select individual intent IDs without running the full dataset.

```powershell
uv run --directory apps/backend python ../../evals/run.py --ids 1,2,3,5,7,9,14 --pause 65 --pricing ../../evals/pricing.example.json --output ../../evals/results/groq-targeted
Get-Content evals/results/groq-targeted/summary.md
```

The supplied Pune seed catalog has no paneer biryani for intent 5. A
no-match response should ask about alternatives. Verify high-total
confirmation separately with an available dish and an explicit quantity.
