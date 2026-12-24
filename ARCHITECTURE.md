# Architecture

Twiggy runs as one ASGI process. A shared Python service owns commerce policy, so a browser, an MCP assistant and an API caller all receive the same decision for the same user and cart.

```mermaid
flowchart TD
  B[Browser] -->|Bearer /api/chat| A[FastAPI authentication]
  B -->|REST + SSE| A
  X[MCP client] -->|Bearer /mcp| A
  A -->|Streamable HTTP| T[FastMCP registry]
  A --> G[Genie conversation planner]
  G -->|call_tool| T
  G -. unfamiliar requests only .-> L[Optional search proposal]
  A -->|REST| C[Commerce policies]
  T --> C
  C --> D[(SQLite WAL)]
  G --> D
  C --> J[Indexed catalogue]
  A -->|status stream| B
```

## Request and data boundaries

1. The ASGI middleware verifies a random bearer token against a stored SHA-256 digest and expiry. The authenticated user ID lives in a request-scoped context variable that propagates through threadpool calls. MCP does not accept a user ID. The web chat invokes the official SDK registry in process and receives the same validated structured results as the remote transport.
2. The catalogue loader indexes the supplied JSON by stable dish and restaurant IDs. Restaurant descriptions are removed before indexing. The original files remain outside the static directory. No description, token or profile is sent to a model. The browser escapes catalogue and profile strings and renders chat text via text nodes.
3. Search intersects requested constraints with the saved profile. It returns up to three matching dishes per kitchen. Menus give the full compatible list. The availability flag in the dataset is authoritative. Travel minutes are the ceiling of great-circle distance in km multiplied by 60/25. A dish adds its own preparation time. A cart uses the slowest preparation time because items from one kitchen can cook together.
4. Each write uses a SQLite transaction with an immediate write lock. A candidate cart is assembled and validated in full before replacing existing lines. Failure leaves the previous cart intact. Every preview and checkout rebuilds the snapshot and repeats the checks using server prices. Quantities and integer rupee totals cannot be supplied as trusted bill amounts.

## Data model

| Store | Key and important fields | Purpose |
| --- | --- | --- |
| `users` | id, unique nullable email, Argon2id hash, validated profile JSON, creation time | Guest and registered identities |
| `sessions` | token digest, user FK, expiry | Seven-day authentication and logout |
| `cart` | user FK + dish ID, quantity 1–50 | One mutable cart per account |
| `previews` | user FK, confirmation digest, snapshot digest, expiry, optional second digest | One current checkout capability |
| `orders` | random order ID, user FK, immutable cart JSON, creation time, cancellation flag | Auditable prices and destinations |
| `conversation` | user FK, current JSON state | Narrower limits, offered IDs and the chat's pending checkout capability |
| JSON catalogue | restaurant ID, dish ID and parent restaurant | Read-only seed, 120 restaurants and 3,000 dishes |

Authentication tokens are stored as digests. Genie needs the pending checkout IDs across turns, so the internal conversation state holds those short-lived values. They are omitted from browser tool traces. Protect the database and its backups. The browser keeps the session bearer in local storage for refreshes, so the main page uses a self-only content security policy. A hardened public service should use HttpOnly session cookies with CSRF protection for browser traffic and keep bearer auth for external clients.

## Approval and ordering

```mermaid
sequenceDiagram
  participant U as User
  participant G as Genie or external client
  participant C as Commerce
  G->>C: preview_order
  C-->>G: cart, total, destination, ETA, single-use ID
  G->>U: Show preview and ask
  U->>G: Yes
  G->>C: place_order with ID
  opt Total above ₹2,000
    C-->>G: Second challenge, no order
    G->>U: Confirm the exact total again
    U->>G: Yes
    G->>C: place_order with both IDs
  end
  C->>C: Revalidate, insert order, consume preview, empty cart
  C-->>G: Order ID and status
```

The preview expires after five minutes. Creating another, editing a cart, changing a profile or starting a new chat invalidates it. Checkout holds the write lock from ID comparison through order creation and consumption. Racing clients can create only one order. A valid ID demonstrates a recent preview of this exact cart. External assistants are responsible for obtaining actual human consent. In Genie, only a separate explicit affirmative turn can reach the placement branch. A declined or unrelated chat turn discards its pending ID.

The simulator derives status from the order timestamp. Each interval advances one stage from PLACED to ACCEPTED, PREPARING, OUT_FOR_DELIVERY and DELIVERED. Cancellation is terminal and allowed only in the first two stages. The SSE endpoint reads the account-scoped order once per second, sends changes, and exits at delivery or cancellation. Restarts preserve progress without a scheduler or job queue. Demo time is accelerated relative to the displayed delivery ETA.

## How Genie decides

- A concrete request becomes structured filters and a quantity. For a ranked match, Genie checks the menu, changes the cart and previews it. A request to browse returns options. Ordinals such as “the second one” resolve to the last offered IDs.
- A vague request or edit with no unique target produces one question. Empty search results never authorize an unrelated substitute. The “usual” is the most common first dish across recent non-cancelled orders and is checked again against the current profile.
- An optional model receives the search schema for unfamiliar phrasing. Only a validated search proposal can be used. Its results always require selection. The model never receives a purchase function or order capability. Invalid output and timeouts lead to clarification.
- The planner recognizes common English and Hinglish patterns. Unusual negation, many dishes in one sentence and unsupported allergens remain limitations. Save dietary restrictions in the profile for enforcement across all clients.

## Trade-offs and next steps

SQLite WAL makes a single small deployment reproducible. It serializes writes. The turn lock and rate limits are process-local. Before scaling out, move user state to PostgreSQL, use transactional row locks, centralize rate limits and coordinate turns across workers. The fixed catalogue and city-centre fallback make ETA reproducible. A production version would add geocoding, live kitchen availability, a real courier feed and retention controls for addresses.
