# Walkthrough

## Three-line project summary

Twiggy Genie finds a meal in six cities, checks diet, allergens, budget and ETA, then waits for confirmation before a simulated order.  
Python, FastAPI and the official MCP SDK power 11 typed tools, streaming chat, cart edits and live tracking, with 40 reproducible evaluation cases.  
Next I’d add address geocoding and move order state to PostgreSQL for multi-instance deployment.

## Five-minute demonstration

1. Start a guest session. Ask “Something spicy under ₹300 in 30 minutes, no peanuts.” Expand the tool trace. Explain how restaurant distance and dish prep time determine the ETA.
2. Decline, clear the cart and set the budget to ₹1,200. Ask for spicy paneer, then “make it two” and “swap the paneer for something less spicy.” Confirm and watch the status change.
3. Run `uv run python -m scripts.mcp_smoke`. Show the denied non-vegetarian dish and the rejected replay in [the client](../scripts/mcp_smoke.py).
4. Set a ₹3,000 budget in Bengaluru and ask “Add D0001 for 6.” The first yes returns a challenge. Open Orders to show no new order. A second yes completes checkout.
5. Show [all 40 outcomes](../eval-results.json), including the five misses. Explain how an unfulfillable order differs from a guardrail violation.

## Questions worth understanding

**Why does the confirmation live in code?** A prompt cannot bind a cart to its owner, price, expiry and one-time use. The server checks those properties and commits the order in one transaction. Read `preview` and `place` in [commerce.py](../twiggy/commerce.py).

**When does Genie ask?** A missing target such as “make it two” on an empty cart needs a dish. A search with no compatible dishes needs a new choice. With one clear item it can edit and preview immediately. No search or edit is consent.

**What failed during development?** A request for chicken biryani in Delhi initially matched chicken rolls sold by Biryani Express. Terms were split across restaurant and dish names. Search now requires a match within a field, and the planner verifies requested dish terms against the dish itself. The [regression test](../tests/test_http.py) checks that the cart stays empty.

**How are injected descriptions handled?** The loader drops all restaurant descriptions. Check R007 in the raw data and compare it with the returned menu. R007 is Dosa Junction 7. The sample request for Spice House 7 names a restaurant that does not exist.

**What would you change for production?** Enforce distributed rate limits and idempotency, use PostgreSQL and a real address service, and collect explicit consent through a trusted customer surface for third-party clients.
