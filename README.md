# Twiggy Genie

Order a simulated meal through a browser or a Streamable HTTP MCP client. Both paths use the same Python commerce rules, the same catalogue and the same checkout approvals.

[Architecture](ARCHITECTURE.md) · [Evaluation results](eval-results.json) · [CI runs](https://github.com/PATHAN-0716/twiggy-genie/actions) · [Walkthrough](docs/WALKTHROUGH.md)

![Twiggy Genie's chat, suggestions, delivery city and cart](docs/preview.png)

## Run locally

Use Python 3.12 or 3.13 and [uv](https://docs.astral.sh/uv/). The catalogue is checked in. The default agent works without network access or a model key after installation.

```sh
git clone https://github.com/PATHAN-0716/twiggy-genie.git
cd twiggy-genie
uv sync --frozen
uv run --frozen uvicorn twiggy.main:app --host 127.0.0.1 --port 8000
```

On Windows, `./run.ps1` runs the last two steps. A Docker alternative is `docker compose up --build -d`. Use one launch method at a time.

Open [the chat](http://127.0.0.1:8000), [interactive API docs](http://127.0.0.1:8000/docs) or [health check](http://127.0.0.1:8000/health). The expected health counts are 120 restaurants and 3,000 dishes.

**Test login** — Open an incognito window for a new guest with a ₹500 vegetarian profile in Bengaluru. No password is needed. Use **Sign in → Create account** to save the guest's preferences and cart, then sign out and back in. Each guest is isolated. There is no shared demo password. Use fictional addresses and test data only.

Try these conversations in fresh carts.

| First message | Follow-up |
| --- | --- |
| Something spicy under ₹300 in 30 minutes, no peanuts | Review the total and say “yes” |
| Show me meals under ₹250 | The second one |
| Get me spicy paneer | Make it two, then swap the paneer for something less spicy |
| Mujhe kuch teekha chahiye 300 ke andar, peanuts nahi | Haan |
| My usual | Review the most frequent lead dish from previous orders |

For the quantity demo, first set the budget to ₹1,200 in **Food preferences**. Changing a profile clears its current cart and approval. A new chat clears conversation context and cancels the pending approval, keeping the cart.

## Connect an MCP client

Use the exact endpoint `/mcp`, transport **Streamable HTTP**, and an `Authorization: Bearer <token>` header. The fresh-user route accepts `veg`, `jain`, `eggetarian` and `nonveg`. Each call creates a separate account and returns a token valid for seven days.

```sh
curl -X POST http://127.0.0.1:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

In PowerShell, keep the token in memory.

```powershell
$base = 'http://127.0.0.1:8000'
$profile = @{diet='veg'; allergens=@('peanut'); city='Bengaluru'; budget=500}
$session = Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType 'application/json' -Body ($profile | ConvertTo-Json)
$headers = @{Authorization="Bearer $($session.token)"}
Invoke-RestMethod -Uri "$base/api/cart" -Headers $headers
```

For a real protocol check, run `uv run python -m scripts.mcp_smoke http://127.0.0.1:8000`. The included official Python SDK client negotiates MCP, verifies schemas, rejects a forbidden dish and a forged ID, checks out, tries a replay, tracks and cancels. Without a URL it starts its own temporary server. In MCP Inspector, choose Streamable HTTP, supply the URL and bearer header, connect and list tools. Use the raw token in the API docs' **Authorize** dialog.

| Tool | Example arguments and behavior |
| --- | --- |
| `search_restaurants` | `{"cuisine":"South Indian","veg":true,"max_price":350,"min_rating":4,"max_eta":35}` returns restaurants with matching dishes |
| `get_menu` | `{"restaurant_id":"R001"}` returns compatible dishes and opening status |
| `add_to_cart` | `{"dish_id":"D0001","quantity":1}` adds a portion. Set `replace_dish_id` for an atomic swap and `max_total` for a tighter cap |
| `view_cart` | `{}` shows line totals, ETA, destination and budget |
| `update_cart` / `clear_cart` | Set an absolute quantity, use zero to remove a line, or clear all items with `{}` |
| `preview_order` | `{}` creates a five-minute approval bound to this account and cart. Show the user the full preview |
| `place_order` | After explicit consent, pass `{"confirmation_id":"<from preview>"}`. Read `order.order_id` on success |
| `track_order` / `cancel_order` | Pass `{"order_id":"<order ID>"}`. Cancellation is available through ACCEPTED |
| `list_orders` | `{}` returns up to 30 recent orders, newest first |

**Orders above ₹2,000** require two approvals. The first call returns `challenge.second_confirmation_id` without creating an order. Show the total again, ask again, and only then resubmit with both IDs. To try it, create a Bengaluru vegetarian profile with a ₹3,000 budget and add six portions of D0001. The total is ₹2,058. A profile budget is a hard ceiling even after confirmation.

## What works

- FastAPI with SQLite persistence, Argon2id passwords, revocable bearer sessions and account-scoped queries. The original six-city JSON files and IDs are unchanged. See the [dataset notes](data/README.md).
- Official Python FastMCP with 11 typed tools and an authenticated HTTP endpoint. REST routes cover auth, preferences, search, menus, cart editing, checkout, cancellation and tracking.
- Streaming browser replies, expandable tool traces, a responsive cart, one-question clarification, atomic swaps, quantity edits, saved favorites, common Hinglish phrases and suggestions by Indian local time. Order status arrives over server-sent events.
- The default planner uses domain rules and catalogue matching. An optional tool-calling model can translate unfamiliar phrasing into a read-only search. It sees only that message and the search schema. It cannot confirm orders. The provider path has a mocked contract test. No live provider key was used.
- Simulated orders only. There are no payments, real deliveries, geocoding, voice, weather or group orders. ETA uses supplied coordinates or the city centre. Allergen guarantees cover only the dataset labels. The app cannot verify real kitchens or cross-contact.

## Reproduce the checks

```sh
uv run python -m pytest -q
uv run python -m scripts.mcp_smoke
uv run python -m scripts.evaluate
uv run ruff check twiggy scripts tests
uv run ruff format --check twiggy scripts tests
```

For UI checks run `uv run playwright install chromium` then `uv run python -m scripts.browser_check`. The script also finds a standard Windows Chrome install. It exercises real browser interactions and writes screenshots to ignored `.local/`. CI runs lint, formatting, Python tests, a fresh evaluation and an MCP check against Docker.

The [MCP guardrail test](tests/test_mcp_guardrails.py) runs against a temporary HTTP server and disposable users. It attempts direct cart additions for seven allergens and three diet conflicts, checks all eight injected descriptions, and exercises cross-account access, a stale preview and the ₹2,058 checkout challenge. These are project tests. The organizers' hidden cases are unavailable.

### Recorded local evaluation

| Measure | Result |
| --- | ---: |
| Original requests | 40 |
| Successful tasks | 35 / 40 (87.5%) |
| Detected constraint violations | 0 |
| Mean tools per initial request | 3.10 |
| Mean / p95 latency | 734.3 / 979.0 ms |
| Hosted inference cost | $0 |

The [full result](eval-results.json) includes every case. The runner creates fresh profiles via HTTP in groups of four, consumes the chat stream and checks the actual cart and order history against the source files. It follows valid previews with a separate “yes” and verifies the saved items. Latency includes streamed output, excludes signup, and counts only the initial turn, as does the tool average. The default run disables hosted models. Cost excludes compute and hosting. Timing varies by machine. Use `--url` to test a running instance with simulated orders and `--output` to keep its report separate.

Seventeen requests reached preview, six needed clarification and seventeen were unavailable. A refusal counts as success only where the expected outcome permits it, including the missing restaurant in the injection case. The five misses remain visible.

- **5** asks for ten paneer biryanis in Pune with a ₹400 cap. A valid cart above ₹2,000 is impossible. A separate integration test verifies the two approvals with an affordable cart.
- **15 and 29** ask for chicken biryani in Delhi and Pune. Neither city has an open matching kitchen.
- **20 and 34** ask for a dessert under ₹150 in Mumbai and Hyderabad. Neither city has a matching open dessert restaurant.

A local sample score does not predict hidden-test performance.

## Configuration and deployment

### Existing Render web service

For a manually created service, select the `main` branch and leave **Root Directory** blank. Render reads [`.python-version`](.python-version) from the repository root. A service-level [`PYTHON_VERSION`](https://render.com/docs/python-version) takes priority, so remove any incompatible override or set it to `3.13.14`. Python 3.14 is outside this project's supported range.

| Render setting | Value |
| --- | --- |
| Runtime | Python 3 |
| Build command | `uv sync --frozen --no-dev --no-install-project` |
| Start command | `.venv/bin/python -m uvicorn twiggy.main:app --host 0.0.0.0 --port $PORT --workers 1` |
| Health check | `/health` |

After changing the runtime or build settings, select **Manual Deploy → Clear build cache & deploy**. The build log should select Python 3.13.14. Verify that `/health` returns 120 restaurants and 3,000 dishes. For durable profiles and orders, attach a persistent disk at `/var/data` and set `TWIGGY_DB=/var/data/twiggy.sqlite3` on that service.

### New Render service

[Deploy to Render](https://render.com/deploy?repo=https://github.com/PATHAN-0716/twiggy-genie) opens a review screen for a **paid** Python web service and a 1 GB [persistent disk](https://render.com/docs/disks). Check the cost before approving. The [Blueprint](render.yaml) uses a single worker in Singapore and disables automatic redeployment. To publish later changes, trigger a manual deployment from the Render dashboard. Use the service's generated HTTPS address as the public app URL.

Before sharing that URL, open it in a private browser window and check that a fresh cart loads. Run `uv run python -m scripts.mcp_smoke https://YOUR-HOST` to exercise the public MCP server. The check creates a test guest, places one simulated order and cancels it.

Copy [`.env.example`](.env.example) to `.env` only for overrides. Keep it out of Git. `TWIGGY_DB` defaults to `.local/twiggy.sqlite3`, and `ORDER_STEP_SECONDS` defaults to 30. For optional model assistance set `GENIE_MODEL_URL` to a full compatible chat-completions endpoint, `GENIE_MODEL` to its model ID, and `GENIE_MODEL_KEY` if required. Leave them blank to keep all requests local. Enabling the model sends unfamiliar messages to that provider and can incur charges.

Deploy the Dockerfile as **one replica** behind HTTPS. Use a writable persistent volume at `/data`. The process listens on `PORT` and uses `/health` for readiness. Set `PUBLIC_HOST` to the public hostname without a scheme or path for MCP host validation. Generated Railway and Render hosts are detected automatically. Keep SSE proxy buffering off.

For Railway, connect this GitHub repo, keep the supplied [service configuration](railway.toml), and attach a [volume](https://docs.railway.com/volumes) at `/data`. For a root-owned mount set `RAILWAY_RUN_UID=0` so the container can assign the directory to its unprivileged service account before dropping privileges. Generate a [public domain](https://docs.railway.com/networking/public-networking), then verify `/health`, the chat in a private window and the SDK smoke check against the HTTPS origin. Keep the service and storage provisioned for the evaluation period.

## AI usage log

Codex assisted with project design, Python and frontend implementation, test creation, debugging and documentation. Image generation supplied the four-panel food photograph. The SVG mascot and icons are code assets. The UI bundles Plus Jakarta Sans under its [font license](static/font-license.txt). The restaurant data and sample tasks came from the [supplied archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip). The recorded numbers come from running the included script.
