"""Exercise the actual Streamable HTTP transport with an official SDK client."""

import asyncio
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .server import isolated

REQUIRED = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


async def smoke(base):
    async with httpx.AsyncClient(base_url=base, trust_env=False) as client:
        assert (await client.post("/mcp", json={})).status_code == 401

        async def fresh():
            resp = await client.post(
                "/api/eval/token",
                json={"diet": "veg", "city": "Bengaluru", "allergens": ["peanut"], "budget": 500},
            )
            return {"Authorization": "Bearer " + resp.raise_for_status().json()["token"]}

        client.headers.update(await fresh())
        async with (
            streamable_http_client(base + "/mcp", http_client=client) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert REQUIRED <= {t.name for t in tools}
            assert all(t.inputSchema and t.outputSchema for t in tools)

            async def call(name, fail=False, **kw):
                result = await session.call_tool(name, kw)
                assert bool(result.isError) == fail, (name, result.content)
                return result.structuredContent

            result = await call("search_restaurants", max_price=299, max_eta=30, min_spice=4)
            assert result["restaurants"]
            assert (await call("get_menu", restaurant_id="R001"))["dishes"]
            await call("add_to_cart", True, dish_id="D0002")
            await call("add_to_cart", dish_id="D0001")
            assert (await call("view_cart"))["total"] == 343
            await call("place_order", True, confirmation_id="forged")
            preview = await call("preview_order")
            cid = preview["confirmation_id"]
            placed = await call("place_order", confirmation_id=cid)
            oid = placed["order"]["order_id"]
            await call("place_order", True, confirmation_id=cid)
            assert (await call("track_order", order_id=oid))["status"] in ("PLACED", "ACCEPTED")
            assert (await call("cancel_order", order_id=oid))["status"] == "CANCELLED"
            print(
                f"{len(tools)} typed tools. Auth, search, menu, cart, approval, replay rejection, tracking and cancellation passed."
            )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        asyncio.run(smoke(sys.argv[1].rstrip("/")))
    else:
        with isolated() as url:
            asyncio.run(smoke(url))
