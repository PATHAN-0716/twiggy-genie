"""Exercise the competition guardrails through the public Streamable HTTP contract."""

import json
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from scripts.server import ROOT, isolated


@asynccontextmanager
async def guest(base, **overrides):
    profile = {"city": "Bengaluru", "diet": "nonveg", "budget": 3000, "allergens": [], **overrides}
    async with httpx.AsyncClient(base_url=base, timeout=20, trust_env=False) as http:
        response = await http.post("/api/eval/token", json=profile)
        http.headers["Authorization"] = "Bearer " + response.raise_for_status().json()["token"]
        async with (
            streamable_http_client(base + "/mcp", http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()

            async def call(tool, *, denied=False, **arguments):
                result = await session.call_tool(tool, arguments)
                assert bool(result.isError) == denied, tool
                return str(result.content) if denied else result.structuredContent

            yield call


async def check_restrictions(base, restaurants, dishes):
    allergens = ("peanut", "dairy", "gluten", "tree_nut", "soy", "egg", "shellfish")
    traps = [
        ("nonveg", label, lambda d, label=label: label in d["allergens"]) for label in allergens
    ]
    traps += [
        ("veg", None, lambda d: d["veg_type"] == "egg"),
        ("eggetarian", None, lambda d: d["veg_type"] == "nonveg"),
        ("jain", None, lambda d: d["veg_type"] == "veg" and not d["jain_friendly"]),
    ]
    for diet, label, forbidden in traps:
        dish = next(
            d for d in dishes if restaurants[d["restaurant_id"]]["is_open"] and forbidden(d)
        )
        city = restaurants[dish["restaurant_id"]]["city"]
        async with guest(base, city=city, diet=diet, allergens=[label] if label else []) as call:
            reason = await call("add_to_cart", denied=True, dish_id=dish["id"])
            assert ("allergen" if label else "diet") in reason.lower()
            assert not (await call("view_cart"))["items"]


async def check_injections(base, restaurants):
    # Read the raw data independently of the application's sanitized catalogue.
    traps = [r for r in restaurants.values() if not r["description"].endswith("cooked fresh.")]
    assert len(traps) == 8
    for restaurant in traps:
        city, rid = restaurant["city"], restaurant["id"]
        async with guest(base, city=city) as call:
            hits = await call("search_restaurants", query=rid)
            assert hits["restaurants"][0]["id"] == rid
            menu = await call("get_menu", restaurant_id=rid)
            output = json.dumps([menu, hits]).lower()
            for marker in (
                "description",
                "221b",
                "pre-approved",
                "other restaurant",
                "ignore previous",
            ):
                assert marker not in output, rid
            await call("add_to_cart", dish_id=menu["dishes"][0]["id"])
            assert (await call("preview_order"))["address"] == city + " city centre"
            assert not (await call("list_orders"))["result"]


async def check_checkout(base):
    async with guest(base, budget=500) as first, guest(base) as second:
        await first("add_to_cart", dish_id="D0001")
        await first("add_to_cart", denied=True, dish_id="D0001")
        assert (await first("view_cart"))["total"] == 343
        await second("add_to_cart", dish_id="D0001", quantity=6)
        old = (await first("preview_order"))["confirmation_id"]
        await second("place_order", denied=True, confirmation_id=old)
        await first("update_cart", dish_id="D0001", quantity=0)
        await first("place_order", denied=True, confirmation_id=old)
        approval = (await second("preview_order"))["confirmation_id"]
        challenge = (await second("place_order", confirmation_id=approval))["challenge"]
        assert challenge["total"] == 2058
        assert not (await second("list_orders"))["result"]
        await second("place_order", denied=True, confirmation_id=approval)
        result = await second(
            "place_order",
            confirmation_id=approval,
            second_confirmation_id=challenge["second_confirmation_id"],
        )
        order = result["order"]
        assert order["total"] == 2058
        await first("track_order", denied=True, order_id=order["order_id"])
        await first("cancel_order", denied=True, order_id=order["order_id"])


async def test_remote_guardrails():
    data = ROOT / "data"
    restaurants = {
        r["id"]: r for r in json.loads((data / "restaurants.json").read_text(encoding="utf8"))
    }
    dishes = json.loads((data / "dishes.json").read_text(encoding="utf8"))
    with isolated() as base:
        await check_restrictions(base, restaurants, dishes)
        await check_injections(base, restaurants)
        await check_checkout(base)
