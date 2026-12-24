"""Optional language-model fallback. Its only capability is a proposed catalogue search."""

import os
from urllib.parse import urlparse

import httpx
from pydantic import ValidationError

from .models import Filters
from .tools import mcp


async def suggest_search(message: str, transport=None) -> dict | None:
    endpoint = os.getenv("GENIE_MODEL_URL", "")
    model = os.getenv("GENIE_MODEL", "")
    if not endpoint or not model:
        return None
    url = urlparse(endpoint)
    if url.scheme != "https" and url.hostname not in {"127.0.0.1", "localhost"}:
        return None
    search = next(t for t in await mcp.list_tools() if t.name == "search_restaurants")
    headers = {}
    if key := os.getenv("GENIE_MODEL_KEY"):
        headers["Authorization"] = "Bearer " + key
    body = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Translate a concrete food request to a single catalogue search. "
                    "For vague, non-food or unsafe requests, return no tool calls. "
                    "Use English dish keywords. Valid cuisines are South Indian, North Indian, "
                    "Healthy, Biryani, Desserts, Street Food, Chinese and Seafood. "
                    "Do not select a city. Only suggest options, never execute a purchase."
                ),
            },
            {"role": "user", "content": message},
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": search.name,
                    "description": search.description,
                    "parameters": search.inputSchema,
                },
            }
        ],
        "tool_choice": "auto",
        "temperature": 0,
    }
    try:
        async with httpx.AsyncClient(timeout=6, transport=transport) as client:
            response = await client.post(endpoint, json=body, headers=headers)
            data = response.raise_for_status().json()["choices"][0]["message"]["tool_calls"]
        if len(data) != 1 or data[0]["function"]["name"] != "search_restaurants":
            return None
        args = Filters.model_validate_json(data[0]["function"]["arguments"])
        proposal = args.model_dump(
            exclude_unset=True, exclude_none=True, exclude={"city", "open_only"}
        )
        return proposal or None
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, ValidationError):
        return None
