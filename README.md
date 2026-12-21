<<<<<<< HEAD
# Twiggy Genie

Twiggy Genie is a natural-language food-ordering project for India AI Open Round 2.
This repository is organized as a backend/web workspace, with the supplied sample
restaurants, dishes, and user intents stored under `data/seed/`.

## Repository layout

- `apps/backend/` — FastAPI application, shared-service package areas, and tests.
- `apps/web/` — reserved for the Next.js web application.
- `data/seed/` — source datasets for restaurants, dishes, and evaluation intents.
- `scripts/` — seed-data inspection and preflight scripts.
- `supabase/migrations/` — database migrations.
- `evals/results/` — evaluation outputs.

## Development setup

Python 3.12 and [uv](https://docs.astral.sh/uv/) are used for the backend workspace.
From the repository root:

```powershell
uv sync --all-packages --all-groups
uv run --directory apps/backend uvicorn app.main:app --reload
```

The API currently exposes `GET /health`. The evaluation-token and commerce
integrations are not implemented yet.

Run backend tests and inspect the supplied datasets with:

```powershell
uv run --directory apps/backend pytest
uv run python scripts/inspect_data.py
uv run python scripts/seed.py
```

`scripts/seed.py` currently validates the seed files only; database writes will
be added alongside the Supabase schema and seeding implementation.

Copy `.env.example` to `.env` and fill in credentials when integrating Supabase
and Gemini. Do not commit `.env` or service-role credentials.
=======
# India_AI_open_project
Twiggy Genie: AI-powered food ordering over remote MCP (Streamable HTTP) with a Commerce API, streaming web agent, and code-level safety guardrails. Built for India AI Open Round 2.
>>>>>>> 9c5edd1793624e5ec556c3374ee5210549546604
