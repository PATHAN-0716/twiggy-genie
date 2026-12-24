import asyncio
import json
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from swagger_ui_bundle import swagger_ui_path

from . import commerce as shop
from . import db
from .agent import Genie
from .models import ALLERGENS, CITIES, Add, Confirm, Edit, Filters, Profile
from .tools import mcp

transport = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(app):
    db.setup()
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie", version="1.0", lifespan=lifespan, docs_url=None, redoc_url=None)
assets = db.ROOT / "static"
app.mount("/static", StaticFiles(directory=assets), name="static")
PUBLIC = {"/api/auth/signup", "/api/auth/login", "/api/eval/token", "/api/config"}
limits = defaultdict(deque)

# The same Bearer middleware secures REST and MCP. Describe it to OpenAPI clients too.
default_schema = app.openapi


def schema():
    doc = default_schema()
    doc["components"]["securitySchemes"] = {"session": {"type": "http", "scheme": "bearer"}}
    for path, operations in doc["paths"].items():
        if path.startswith("/api/") and path not in PUBLIC:
            for operation in operations.values():
                operation["security"] = [{"session": []}]
    return doc


app.openapi = schema


@app.get("/docs", include_in_schema=False)
def docs():
    return FileResponse(assets / "api.html")


@app.get("/docs/{file}", include_in_schema=False)
def swagger_asset(file: str):
    if file not in {"swagger-ui-bundle.js", "swagger-ui.css"}:
        raise db.Problem("Asset not found.", 404)
    return FileResponse(Path(swagger_ui_path) / file)


def throttle(scope, path):
    if path not in PUBLIC - {"/api/config"} and path != "/api/chat":
        return
    key = ((scope.get("client") or ("local",))[0], path)
    now = time.monotonic()
    if len(limits) > 4096:
        for old in list(limits):
            if not limits[old] or limits[old][-1] < now - 60:
                del limits[old]
    q = limits[key]
    while q and q[0] < now - 60:
        q.popleft()
    if len(q) >= (12 if path.startswith("/api/auth") else 180):
        raise db.Problem("Too many requests. Wait one minute.", 429)
    q.append(now)


class Auth:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"].rstrip("/")
        headers = Headers(scope=scope)
        key = None

        async def secure(message):
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                out["X-Content-Type-Options"] = "nosniff"
                out["Referrer-Policy"] = "no-referrer"
                out["Content-Security-Policy"] = (
                    "default-src 'self'; img-src 'self' data:; style-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
                )
                if path == "/docs":
                    out["Content-Security-Policy"] = out["Content-Security-Policy"].replace(
                        "style-src 'self'", "style-src 'self' 'unsafe-inline'"
                    )
                if not path.startswith("/static/"):
                    out["Cache-Control"] = "no-store"
            await send(message)

        try:
            if path.startswith("/api/") or path == "/mcp":
                try:
                    throttle(scope, path)
                    auth = headers.get("authorization", "").split()
                    token = auth[1] if len(auth) == 2 and auth[0].lower() == "bearer" else ""
                    if path not in PUBLIC or (token and path == "/api/auth/signup"):
                        key = db.actor.set(await run_in_threadpool(db.identify, token))
                        scope["token"] = token
                except db.Problem as e:
                    return await JSONResponse(
                        {"detail": str(e)},
                        status_code=e.status,
                        headers={"WWW-Authenticate": "Bearer"} if e.status == 401 else {},
                    )(scope, receive, secure)
            await self.app(scope, receive, secure)
        finally:
            if key is not None:
                db.actor.reset(key)


app.add_middleware(Auth)


@app.exception_handler(db.Problem)
async def problem(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    error = exc.errors()[0]
    return JSONResponse({"detail": f"{error['loc'][-1]} — {error['msg']}"}, status_code=422)


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(assets / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "restaurants": len(shop.RESTAURANTS), "dishes": len(shop.DISHES)}


@app.get("/api/config")
def config():
    return {"cities": list(CITIES), "allergens": ALLERGENS, "step_seconds": shop.STEP}


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class Registration(Credentials):
    profile: Profile = Field(default_factory=Profile)


@app.post("/api/eval/token")
def test_token(profile: Profile):
    return {"token": db.create_user(profile)}


@app.post("/api/auth/signup", status_code=201)
def signup(req: Registration):
    return {
        "token": db.create_user(
            req.profile, str(req.email).lower(), req.password, db.actor.get(None)
        )
    }


@app.post("/api/auth/login")
def login(req: Credentials):
    return {"token": db.login(str(req.email).lower(), req.password)}


@app.post("/api/auth/logout")
def logout(request: Request):
    with db.transaction(True) as conn:
        conn.execute("DELETE FROM sessions WHERE digest=?", (db.digest(request.scope["token"]),))
    return {"ok": True}


@app.get("/api/profile")
def get_profile():
    with db.transaction() as conn:
        email = conn.execute("SELECT email FROM users WHERE id=?", (db.actor.get(),)).fetchone()[0]
        return {"email": email, "profile": db.profile(conn)}


@app.put("/api/profile")
def change_profile(req: Profile):
    return db.set_profile(req)


@app.get("/api/restaurants")
def restaurants(filters: Annotated[Filters, Query()]):
    return shop.search(filters)


@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str):
    return shop.menu(restaurant_id)


@app.get("/api/cart")
def view():
    return shop.view()


@app.post("/api/cart")
def add(req: Add):
    return shop.add(req)


@app.patch("/api/cart/{dish_id}")
def edit(dish_id: str, req: Edit):
    return shop.edit(dish_id, req.quantity, req.max_total)


@app.delete("/api/cart")
def clear():
    return shop.clear()


@app.post("/api/orders/preview")
def preview():
    return shop.preview()


@app.post("/api/orders")
def place(req: Confirm):
    return shop.place(req)


@app.get("/api/orders")
def history():
    return shop.history()


@app.get("/api/orders/{order_id}")
def track(order_id: str):
    return shop.track(order_id)


@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id: str):
    return shop.cancel(order_id)


def event(name, data):
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def stream(generator):
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache, no-transform"},
    )


@app.get("/api/orders/{order_id}/events")
async def updates(order_id: str):
    order = await run_in_threadpool(shop.track, order_id)

    async def generate(current):
        last = None
        count = 0
        while True:
            if current.status != last:
                yield event("order", current.model_dump())
                last = current.status
            if last in ("DELIVERED", "CANCELLED"):
                break
            if count % 12 == 11:
                yield ": keepalive\n\n"
            await asyncio.sleep(1)
            count += 1
            current = await run_in_threadpool(shop.track, order_id)

    return stream(generate(order))


class Message(BaseModel):
    message: str = Field(min_length=1, max_length=600)


# Serialize turns per account, including concurrent tabs. Deploy one process with SQLite.
active = set()


@app.post("/api/chat/reset")
def reset_chat():
    with db.transaction(True) as conn:
        db.invalidate(conn)
        conn.execute("DELETE FROM conversation WHERE uid=?", (db.actor.get(),))
    return {"ok": True}


@app.post("/api/chat")
async def chat(req: Message):
    uid = db.actor.get()
    if uid in active:
        raise db.Problem("Wait for the current reply to finish.", 409)
    active.add(uid)

    async def generate():
        queue = asyncio.Queue()

        async def respond():
            try:
                await Genie(lambda name, data: queue.put_nowait((name, data))).reply(req.message)
            except Exception:
                import logging

                logging.getLogger("twiggy").exception("Chat turn failed")
                queue.put_nowait(("error", "That request failed. Check your cart and try again."))
            finally:
                queue.put_nowait(None)

        task = asyncio.create_task(respond())
        try:
            while (item := await queue.get()) is not None:
                yield event(*item)
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            active.discard(uid)

    return stream(generate())


# Last mount preserves FastMCP's exact /mcp path without redirects.
app.mount("/", transport)
