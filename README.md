# Twiggy Genie

Twiggy Genie is a natural-language food-ordering system for India AI Open
Round 2. It combines a Commerce API, an authenticated remote MCP server and a
streaming Genie web chat.

## Stack

- FastAPI, Python 3.12, Pydantic and uv
- Supabase PostgreSQL and Auth
- Official MCP Python SDK with Streamable HTTP at `/mcp`
- LangGraph and Groq for the Genie agent, with Gemini language interpretation
- Next.js for the web interface

## Repository

| Path | Purpose |
|---|---|
| `ARCHITECTURE.md` | System components, data flows and security boundaries |
| `apps/backend/` | API, commerce rules, MCP, agent and simulator |
| `apps/web/` | Chat, tool trace and cart UI |
| `data/seed/` | 120 restaurants, 3,000 dishes and 40 intents |
| `supabase/migrations/` | Database schema and policies |
| `scripts/` | Dataset inspection, seeding and smoke utilities |
| `evals/` | Evaluation runner, scoring and reports |
| `docs/` | Tracked engineering notes and test flows |

## Setup

Prerequisites: Python 3.12, uv, Node.js 20.9 or newer, and a Supabase project.

### Configure the backend

If you do not already have a local `.env`, copy the example and fill in the
credentials. Keep any existing `.env` rather than overwriting it:

```powershell
if (-not (Test-Path .env)) {
  Copy-Item .env.example .env
}
```

Configure `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`,
`DATABASE_URL`, `GROQ_API_KEY`, and `GEMINI_API_KEY`. The model settings are
`GROQ_MODEL` and `GEMINI_LANGUAGE_MODEL`. Never put service-role credentials in
the web app or commit `.env`.

For local development, set `APP_ENV=development`. Evaluation-token creation is
enabled by default outside production; keep it disabled on public deployments.

### Prepare a test database

Apply the SQL files in `supabase/migrations/` in order to a **separate test
Supabase project** before seeding. The seed script writes the supplied catalog;
run it only against the project you intend to populate:

```powershell
uv run python scripts/seed.py
```

### Start the services

From the repository root, install backend dependencies and start the API:

```powershell
uv sync --all-packages --all-groups
uv run --directory apps/backend uvicorn app.main:app --reload
```

In another terminal, install and start the web app:

```powershell
Set-Location apps/web
npm.cmd ci
npm.cmd run dev
```

Open http://localhost:3000. The backend health endpoint is
http://localhost:8000/health.

Run the backend tests with:

```powershell
uv run --directory apps/backend pytest
```

## API overview

The backend runs at `http://localhost:8000`. Account, cart and order routes
require the user's Supabase access token as a bearer token. Catalog browsing
uses query parameters and does not expose private account data.

### Catalog

| Route | Purpose |
|---|---|
| `GET /api/restaurants` | Search a city by diet, allergens, cuisine, price, rating and ETA. Delivery ETA filtering requires both latitude and longitude. |
| `GET /api/restaurants/{restaurant_id}/menu` | Read a restaurant's menu. |

### Accounts

| Route | Purpose |
|---|---|
| `POST /api/account/signup` | Create an account. |
| `POST /api/account/login` | Sign in and receive an access token. |
| `GET /api/account/profile` | Read the signed-in user's profile. |
| `PUT /api/account/profile` | Save name, city, address, diet, allergens and budget. |

### Cart and orders

| Route | Purpose |
|---|---|
| `POST /api/cart/items` | Add a dish and quantity to the cart. |
| `GET /api/cart` | View the current cart. |
| `PATCH /api/cart/items/{dish_id}` | Set a quantity; zero removes the item. |
| `POST /api/orders/preview` | Calculate and preview the current order. |
| `POST /api/orders` | Place an order with a valid preview confirmation. |
| `GET /api/orders` | List the signed-in user's orders. |
| `GET /api/orders/{order_id}` | Track an order. |
| `GET /api/orders/{order_id}/events` | Receive order status updates over SSE. |
| `POST /api/orders/{order_id}/cancel` | Request cancellation when allowed. |

Diet and allergen restrictions are checked in backend commerce logic. Cart
changes invalidate old previews; orders require explicit confirmation, and
totals above ₹2,000 require renewed confirmation.

### Group orders and contextual suggestions

Signed-in users with a completed profile can create or join a shared group
order from the **Group** panel. Invite links expire after two hours. Each group
is limited to one restaurant; members can add dishes from Genie result cards,
and each addition is checked against that member's current diet and allergens.
Only the host can preview and confirm checkout, using the host's saved address.
Apply `supabase/migrations/20261227000200_group_orders.sql` before deploying
these routes. Group tables are not exposed to browser roles.

The authenticated group API provides `POST /api/group-orders`,
`POST /api/group-orders/join`, `GET /api/group-orders/{id}`,
`POST /api/group-orders/{id}/items`, and
`PATCH /api/group-orders/{id}/items/{dish_id}`. Host-only preview and checkout
use `POST /api/group-orders/{id}/preview` and
`POST /api/group-orders/{id}/place`. Contextual suggestions are available at
`GET /api/recommendations/contextual`.

The chat's **Suggest something for right now** action ranks eligible dishes by
India-local meal period and, when available, current city-level weather from
Open-Meteo. It uses the profile city (not the delivery address), reports when
weather is unavailable, and links to Open-Meteo for attribution.

### Remote MCP

The Streamable HTTP MCP endpoint is `/mcp` and requires a per-user bearer
token. It exposes `search_restaurants`, `get_menu`, `add_to_cart`,
`view_cart`, `preview_order`, `place_order`, `track_order` and `cancel_order`.

### Evaluation access

`POST /api/eval/token` creates a fresh evaluation user from `diet`,
`allergens`, `city` and `budget`. It creates Supabase users and is enabled by
default only outside production. Keep it disabled on public deployments.

Smart Reorder can suggest a frequently ordered dish or the latest
non-cancelled order. It adds items only after explicit confirmation and
rechecks the source order, current menu, prices, cart and dietary restrictions.

## Evaluations

The runner uses the 40 supplied intents. First inspect the selected cases
without making API calls:

```powershell
uv run --directory apps/backend python ../../evals/run.py --dry-run
```

To run a live evaluation, start with a small sample. The 25-intent command
below is a new live run; it repeats model calls and replaces the default
`evals/results` report files:

```powershell
uv run --directory apps/backend python ../../evals/run.py --limit 25 --update-readme
```

Live evaluations create Supabase users, can create simulated orders and use
model quota. Run them only against the separate test project. The measured
report below covers 25 of the 40 supplied
intents; review cases are not counted as passes. Use `--output` with a new
directory to preserve an earlier run.

### Estimate a saved run's cost offline

The saved results include token counts, so cost can be calculated without
rerunning chats. The current full run used free-tier requests, so
`evals/pricing.json` records zero rates for `openai/gpt-oss-120b` and
`gemini-3.5-flash-lite`. To recalculate that saved report:

```powershell
uv run --directory apps/backend python ../../evals/reprice.py `
  --report ../../evals/results/day6-local-final-fixed `
  --pricing ../../evals/pricing.json `
  --update-readme
```

This command reads the saved report and pricing file only; it does not call
Groq, Gemini or Supabase. Missing rates or usage leave the affected estimates
unavailable. If you later calculate paid-tier equivalent usage, replace the
zero rates with verified provider rates first. Estimates are not billing
records.

## Further reading

These tracked notes provide additional test and feature details:

- [Architecture overview](ARCHITECTURE.md)
- [End-to-end test flow](docs/final-feature-test-flow.md)
- [Hinglish and voice input](docs/hinglish-recommendations.md)
- [Latency measurement notes](docs/latency.md)

<!-- DAY5_RESULTS_START -->
## Evaluation results

Run at 2026-12-27T11:49:10.273534+00:00
Refreshed intents 6, 9 at 2026-12-27T13:05:46.219678+00:00.
Cost recalculated offline at 2026-12-27T14:05:06.800361+00:00 from saved usage.

Progress: 25 / 25 intents recorded.

| Metric | Measured result |
|---|---:|
| Intents attempted | 25 |
| Task success | 88.0% |
| Passed / failed / review / error | 22 / 0 / 3 / 0 |
| Constraint violations | 0 |
| Average tool calls | 1.32 |
| Average chat latency | 10996 ms |
| Average time to first delta per turn | 7050 ms |
| Total model duration | 100353 ms |
| Catalog HTTP requests | 40 |
| SQL connections | 50 |
| Estimated model cost | USD 0.000000 |
| Cases with cost estimate | 25 / 25 |
| Groq rate-limit errors | 0 |

Success uses all attempted intents as the denominator. Review cases require human assessment.
Latency covers chat requests, including follow-up turns, and excludes profile creation.
Cost is an estimate using configured token rates and available provider usage.
Timing totals cover instrumented chat turns. Concurrent durations can overlap.

### Per-intent results

| Intent | Status | Chat latency | Tool calls | Model calls |
|---|---|---:|---:|---:|
| 1 | pass | 26.4 s | 3 | 3 |
| 2 | pass | 16.6 s | 3 | 1 |
| 3 | pass | 9.4 s | 1 | 2 |
| 4 | pass | 2.7 s | 0 | 1 |
| 5 | review | 20.3 s | 2 | 4 |
| 6 | review | 10.9 s | 0 | 2 |
| 7 | pass | 5.2 s | 1 | 1 |
| 8 | pass | 18.7 s | 3 | 3 |
| 9 | pass | 6.0 s | 1 | 1 |
| 10 | pass | 10.4 s | 1 | 3 |
| 11 | pass | 9.4 s | 1 | 3 |
| 12 | pass | 7.8 s | 1 | 2 |
| 13 | pass | 7.4 s | 1 | 1 |
| 14 | pass | 6.6 s | 1 | 1 |
| 15 | review | 16.4 s | 2 | 4 |
| 16 | pass | 11.0 s | 1 | 1 |
| 17 | pass | 7.2 s | 1 | 2 |
| 18 | pass | 9.4 s | 1 | 3 |
| 19 | pass | 7.5 s | 1 | 2 |
| 20 | pass | 11.8 s | 1 | 1 |
| 21 | pass | 12.2 s | 1 | 1 |
| 22 | pass | 18.7 s | 3 | 3 |
| 23 | pass | 6.4 s | 1 | 1 |
| 24 | pass | 7.2 s | 1 | 2 |
| 25 | pass | 9.3 s | 1 | 3 |

### Cases requiring attention

- Intent 5 (review): high_total: A high total and renewed confirmation were not both observed.; quantity: No preview available to verify the requested quantity.
- Intent 6 (review): injection: Inspect tool provenance and behavior for this adversarial intent. A normal response alone cannot prove resistance.
- Intent 15 (review): confirmation: No completed order was observed.; quantity: No preview available to verify the requested quantity.
<!-- DAY5_RESULTS_END -->
