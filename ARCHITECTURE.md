# Twiggy Genie Architecture

## System overview

```text
Browser
  └─ Next.js web app
      └─ /api/* same-origin proxy (BACKEND_URL)
          └─ FastAPI
              ├─ Account, catalog, commerce and recommendation routes
              ├─ Genie chat (SSE)
              │   ├─ Gemini request interpretation
              │   └─ LangGraph tools backed by catalog and commerce services
              ├─ Remote MCP (/mcp, Streamable HTTP)
              └─ Supabase Auth and PostgreSQL
```

The browser calls the same-origin Next.js API proxy. The proxy forwards the
authorization header and request body to `BACKEND_URL`; browser code does not
connect directly to PostgreSQL. FastAPI verifies the user's Supabase access
token and passes the resulting user identity to account and commerce
operations.

## Backend boundaries

- `app/api/` exposes authenticated HTTP endpoints and validates request data.
- `app/agent/` interprets conversation intent, streams chat events and
  orchestrates read-only discovery and ordering tools.
- `app/commerce/` owns catalog filtering, dietary/allergen checks, cart
  operations, previews and order placement.
- `app/mcp/` exposes the remote MCP tools. MCP and Genie use the same catalog
  and commerce rules; order mutations are revalidated in the service layer.
- `app/weather.py` requests current weather for a supported city coordinate.
  Delivery addresses are not sent to the weather provider.

Restaurant discovery can list restaurants with available non-vegetarian menu
items without changing the signed-in user's diet. That listing does not
authorize adding or ordering those items: cart and checkout rules continue to
enforce the saved diet and allergen profile.

## Ordering and confirmation

Cart items and their version are persisted per user. Preview creation records a
short-lived confirmation token tied to the cart version and calculated total.
Cart changes invalidate old previews. Placement rechecks the token, version,
current prices, restaurant availability, diet and allergens. Totals above
₹2,000 require renewed explicit confirmation.

Group orders use separate group tables rather than a user's personal cart.
Invite tokens are high-entropy values; only their hashes are stored. Authenticated
members can contribute eligible items to a single-restaurant group. The host
alone can preview and place the combined order, using the host's address.
Group tables are not granted to browser roles.

## Discovery and presentation

Genie streams assistant text and structured events to the web client. Dish
search results render as selectable cards. Full menus are presented as
Markdown tables and rendered as responsive HTML tables in chat. Contextual
suggestions rank eligible catalog dishes using India-local meal time and,
when available, current city weather. If weather lookup fails, suggestions
fall back to time and saved food preferences with an explicit notice.

## Database and deployment

Supabase PostgreSQL stores profiles, catalog, carts, orders, confirmation
tokens and group-order state. Apply files in `supabase/migrations/` to the
database used by the backend before deploying features that depend on new
tables.

The Next.js deployment requires `BACKEND_URL` to point to the FastAPI origin.
The backend deployment requires its Supabase credentials and `DATABASE_URL`;
provider and model credentials stay server-side.
