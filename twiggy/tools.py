"""Typed FastMCP tools. Both HTTP callers and Genie use this registry."""

import os
from typing import Annotated

from anyio import to_thread
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field

from . import commerce as shop
from .models import (
    Add,
    Cart,
    Checkout,
    Confirm,
    Diet,
    DishId,
    Filters,
    Menu,
    Money,
    Order,
    Preview,
    Quantity,
    RestaurantId,
    Search,
    Spice,
)

hosts = ["localhost", "127.0.0.1", "[::1]", "testserver"]
allowed = hosts + [host + ":*" for host in hosts]
for key in ("PUBLIC_HOST", "RAILWAY_PUBLIC_DOMAIN", "RENDER_EXTERNAL_HOSTNAME"):
    if value := os.getenv(key):
        allowed.append(value)
mcp = FastMCP(
    "Twiggy Genie",
    stateless_http=True,
    json_response=True,
    instructions="Use the user's saved dietary limits. Show the full preview and ask for explicit permission before place_order. Ask again if it returns a challenge.",
    transport_security=TransportSecuritySettings(
        allowed_hosts=allowed,
        allowed_origins=["http://localhost:*", "http://127.0.0.1:*"]
        + ["https://" + host for host in allowed],
    ),
)

run = to_thread.run_sync


@mcp.tool()
async def search_restaurants(
    query: str = "",
    city: str | None = None,
    cuisine: str = "",
    veg: bool | None = None,
    diet: Diet | None = None,
    max_price: Money | None = None,
    min_rating: Annotated[float, Field(ge=0, le=5)] = 0,
    max_eta: Annotated[int, Field(ge=1, le=600)] | None = None,
    min_spice: Spice = 1,
    max_spice: Spice = 5,
    exclude_allergens: list[str] | None = None,
    open_only: bool = True,
) -> Search:
    """Search local restaurants, dishes or IDs. max_price is INR per item, max_eta is minutes, min_rating is for restaurants. Returns up to three compatible hits per restaurant. Profile limits always apply."""
    params = locals().copy()
    params["exclude_allergens"] = exclude_allergens or []
    return await run(shop.search, Filters(**params))


@mcp.tool()
async def get_menu(
    restaurant_id: RestaurantId,
    query: str = "",
    max_price: Money | None = None,
    veg: bool | None = None,
    diet: Diet | None = None,
    max_eta: int | None = None,
    min_spice: Spice = 1,
    max_spice: Spice = 5,
    exclude_allergens: list[str] | None = None,
) -> Menu:
    """Read compatible dishes, allergens, prices and ETAs. Check is_open before adding."""
    filters = Filters(
        query=query,
        veg=veg,
        diet=diet,
        max_price=max_price,
        max_eta=max_eta,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=exclude_allergens or [],
        open_only=False,
    )
    return await run(shop.menu, restaurant_id, filters)


@mcp.tool()
async def add_to_cart(
    dish_id: DishId,
    quantity: Quantity = 1,
    restaurant_id: RestaurantId | None = None,
    replace_dish_id: DishId | None = None,
    max_total: Money | None = None,
) -> Cart:
    """Add portions or atomically replace an existing dish. Set max_total to honor a narrower request budget. Cannot exceed profile budget or mix restaurants."""
    return await run(shop.add, Add(**locals()))


@mcp.tool()
async def view_cart() -> Cart:
    """View your cart, address, total in rupees and ETA in minutes."""
    return await run(shop.view)


@mcp.tool()
async def update_cart(
    dish_id: DishId, quantity: Annotated[int, Field(ge=0, le=50)], max_total: Money | None = None
) -> Cart:
    """Set an absolute portion count. Zero removes the line. Invalidates checkout."""
    return await run(shop.edit, dish_id, quantity, max_total)


@mcp.tool()
async def clear_cart() -> Cart:
    """Remove all dishes after a clear request from the user."""
    return await run(shop.clear)


@mcp.tool()
async def preview_order() -> Preview:
    """Create a single-use confirmation ID valid for five minutes. Show items, total, address and ETA, then wait for yes."""
    return await run(shop.preview)


@mcp.tool()
async def place_order(confirmation_id: str, second_confirmation_id: str | None = None) -> Checkout:
    """Only after explicit approval, redeem the current preview. If challenge is returned, ask again, then supply BOTH IDs after a second explicit yes."""
    return await run(
        shop.place,
        Confirm(confirmation_id=confirmation_id, second_confirmation_id=second_confirmation_id),
    )


@mcp.tool()
async def track_order(order_id: str) -> Order:
    """Get the current simulator status of one of your own orders."""
    return await run(shop.track, order_id)


@mcp.tool()
async def cancel_order(order_id: str) -> Order:
    """Cancel a placed or accepted order that belongs to you."""
    return await run(shop.cancel, order_id)


@mcp.tool()
async def list_orders() -> list[Order]:
    """Your last 30 orders, newest first. Use for tracking and remembering favorites."""
    return await run(shop.history)
