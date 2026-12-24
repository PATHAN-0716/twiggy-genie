import json

import pytest
from fastapi.testclient import TestClient

from scripts.mcp_smoke import smoke
from scripts.server import isolated
from twiggy.main import app


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    # FastMCP owns one session-manager lifespan per server process.
    with pytest.MonkeyPatch.context() as env:
        env.setenv("TWIGGY_DB", str(tmp_path_factory.mktemp("api") / "test.sqlite"))
        with TestClient(app) as client:
            yield client


@pytest.fixture
def client(server):
    server.headers.pop("Authorization", None)
    return server


def fresh(c, **profile):
    c.headers["Authorization"] = "Bearer " + c.post("/api/eval/token", json=profile).json()["token"]


def ask(c, text):
    r = c.post("/api/chat", json={"message": text})
    assert r.status_code == 200, r.text
    events = [
        (s.split("\n")[0][7:], json.loads(s.split("\n")[1][6:]))
        for s in r.text.strip().split("\n\n")
    ]
    assert events[-1][0] == "result", events
    return events[-1][1]


def test_user_auth(client):
    c = client
    assert c.get("/docs").status_code == 200
    assert c.get("/docs/swagger-ui.css").status_code == 200
    schema = c.get("/openapi.json").json()
    assert schema["paths"]["/api/cart"]["get"]["security"] == [{"session": []}]
    assert c.get("/api/cart").status_code == 401
    assert c.post("/mcp", json={}).status_code == 401
    credentials = {"email": "demo@example.com", "password": "random-sample"}
    fresh(c, city="Mumbai")
    assert c.post("/api/auth/signup", json=credentials).status_code == 201
    assert c.get("/api/cart").status_code == 401
    new = c.post("/api/auth/login", json=credentials)
    c.headers["Authorization"] = "Bearer " + new.json()["token"]
    assert c.get("/api/profile").json()["profile"]["city"] == "Mumbai"
    assert c.get("/api/restaurants?cuisine=Biryani&max_price=340").json()["restaurants"]
    assert c.post("/api/auth/logout").is_success
    assert c.get("/api/profile").status_code == 401
    assert (
        c.post("/api/auth/login", json={**credentials, "password": "incorrect"}).status_code == 401
    )


def test_chat_edits_consent_and_usual(client):
    c = client
    fresh(c, budget=3000)
    assert ask(c, "make it two")["kind"] == "clarify"
    assert ask(c, "order spicy paneer")["kind"] == "preview"
    first = ask(c, "make it two")["cart"]["items"][0]
    assert first["quantity"] == 2
    new = ask(c, "swap the paneer for something less spicy")["cart"]["items"][0]
    assert new["quantity"] == 2 and new["dish"]["spice_level"] < first["dish"]["spice_level"]
    assert ask(c, "no")["kind"] == "declined"
    assert ask(c, "yes")["kind"] == "clarify"
    assert not c.get("/api/orders").json()
    ask(c, "view cart")
    assert ask(c, "yes")["kind"] == "placed"
    assert ask(c, "my usual")["cart"]["items"][0]["dish"]["id"] == new["dish"]["id"]


def test_chat_large_and_ambiguous(client):
    fresh(client, budget=3000)
    assert ask(client, "add D0001 for 6")["kind"] == "preview"
    assert ask(client, "yes")["kind"] == "challenge"
    assert client.get("/api/orders").json() == []
    assert ask(client, "yes")["kind"] == "placed"


def test_safe_search_not_restaurant_name(client):
    fresh(client, city="Delhi", diet="nonveg")
    assert ask(client, "chicken biryani for two")["kind"] == "unavailable"
    assert not client.get("/api/cart").json()["items"]


def test_hinglish_and_limits(client):
    fresh(client, budget=600)
    result = ask(client, "mujhe kuch teekha chahiye 300 ke andar, peanuts nahi")
    dish = result["cart"]["items"][0]["dish"]
    assert dish["price"] <= 300 and "peanut" not in dish["allergens"] and dish["spice_level"] >= 4
    assert ask(client, "make it ten")["kind"] == "blocked"
    assert client.get("/api/cart").json()["items"][0]["quantity"] == 1


async def test_real_mcp_transport():
    with isolated() as base:
        await smoke(base)


def test_select_an_option_with_eta(client):
    fresh(client)
    choices = ask(client, "show me quick meals within 30 minutes")["suggestions"]
    assert len(choices) >= 2 and all(x["eta_minutes"] <= 30 for x in choices)
    selected = ask(client, "the second one")["cart"]
    assert selected["items"][0]["dish"]["id"] == choices[1]["id"]


async def test_model_can_only_suggest_search(monkeypatch):
    import httpx

    from twiggy.planner import suggest_search

    monkeypatch.setenv("GENIE_MODEL_URL", "https://model.example/v1/chat/completions")
    monkeypatch.setenv("GENIE_MODEL", "test")

    def response(name):
        def mock(request):
            body = json.loads(request.content)
            assert [tool["function"]["name"] for tool in body["tools"]] == ["search_restaurants"]
            call = {"name": name, "arguments": json.dumps({"query": "dosa", "open_only": False})}
            return httpx.Response(
                200, json={"choices": [{"message": {"tool_calls": [{"function": call}]}}]}
            )

        return httpx.MockTransport(mock)

    assert await suggest_search("a crispy crepe", response("search_restaurants")) == {
        "query": "dosa"
    }
    assert await suggest_search("a crispy crepe", response("place_order")) is None
