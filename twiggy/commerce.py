"""The only path from the catalogue to an order, shared by every client."""

import json
import math
import os
import re
import secrets
from collections import defaultdict

from . import db
from .db import ROOT, Problem, actor, transaction
from .models import (
    CITIES,
    Add,
    Cart,
    Challenge,
    Checkout,
    Confirm,
    Dish,
    Filters,
    Line,
    Menu,
    Order,
    Preview,
    Profile,
    Restaurant,
    Search,
    city_name,
)

RESTAURANTS = {
    r["id"]: {k: v for k, v in r.items() if k != "description"}
    for r in json.loads((ROOT / "data/restaurants.json").read_text(encoding="utf8"))
}
DISHES = {d["id"]: d for d in json.loads((ROOT / "data/dishes.json").read_text(encoding="utf8"))}
MENUS = defaultdict(list)
for dish in DISHES.values():
    MENUS[dish["restaurant_id"]].append(dish)

STAGES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
STEP = max(1, int(os.getenv("ORDER_STEP_SECONDS", "30")))
TTL = 300
LARGE = 2000


def travel(r, p: Profile):
    lat, lng = CITIES[p.city] if p.lat is None else (p.lat, p.lng)
    a, b = math.radians(lat), math.radians(r["lat"])
    h = (
        math.sin((a - b) / 2) ** 2
        + math.cos(a) * math.cos(b) * math.sin(math.radians(r["lng"] - lng) / 2) ** 2
    )
    km = 12742 * math.asin(min(1, math.sqrt(h)))
    return round(km, 2), math.ceil(km * 60 / 25)


def compatible(d, diet):
    match diet:
        case "jain":
            return d["veg_type"] == "veg" and d["jain_friendly"]
        case "veg":
            return d["veg_type"] == "veg"
        case "eggetarian":
            return d["veg_type"] in ("veg", "egg")
        case "nonveg" | None:
            return True
        case _:
            return False


def conflict(d, p):
    if not compatible(d, p.diet):
        return f"{d['name']} conflicts with your {p.diet} diet."
    unsafe = set(d["allergens"]).intersection(p.allergens)
    if unsafe:
        return "Allergen conflict with " + ", ".join(sorted(unsafe)) + "."
    return None


def restaurant(rid, p):
    r = RESTAURANTS.get(rid)
    if not r or r["city"] != p.city:
        raise Problem(f"Restaurant unavailable in {p.city}.", 404)
    return r


def search(filters: Filters, rid=None):
    with transaction() as conn:
        p = db.profile(conn)
    if filters.city and city_name(filters.city) != p.city:
        raise Problem("Change your delivery city in your profile first.")
    results = []
    for r in RESTAURANTS.values():
        if r["city"] != p.city or (rid and r["id"] != rid):
            continue
        if filters.open_only and not r["is_open"]:
            continue
        if (
            filters.cuisine.casefold() not in r["cuisine"].casefold()
            or r["rating"] < filters.min_rating
        ):
            continue
        km, minutes = travel(r, p)
        matches = []
        for d in MENUS[r["id"]]:
            eta = d["prep_minutes"] + minutes
            if conflict(d, p) or not compatible(d, filters.diet):
                continue
            if set(filters.exclude_allergens).intersection(d["allergens"]):
                continue
            if filters.veg is not None and filters.veg != (d["veg_type"] == "veg"):
                continue
            if d["price"] > min(filters.max_price or p.budget, p.budget):
                continue
            if filters.max_eta and eta > filters.max_eta:
                continue
            if not filters.min_spice <= d["spice_level"] <= filters.max_spice:
                continue
            terms = filters.query.casefold().split()
            ids = [word for word in terms if re.fullmatch(r"r\d{3}", word)]
            if any(word != r["id"].lower() for word in ids):
                continue
            words = [word for word in terms if word not in ids]
            fields = (d["name"], d["id"], r["name"], r["cuisine"])
            if not any(all(word in field.casefold() for word in words) for field in fields):
                continue
            matches.append(Dish(**d, eta_minutes=eta))
        if matches:
            matches.sort(key=lambda d: (-d.rating, d.eta_minutes, d.price))
            results.append(
                Restaurant(
                    **r,
                    distance_km=km,
                    travel_minutes=minutes,
                    eta_minutes=min(d.eta_minutes for d in matches),
                    min_price=min(d.price for d in matches),
                    matches=matches if rid else matches[:3],
                )
            )
    return Search(restaurants=sorted(results, key=lambda r: (-r.rating, r.eta_minutes)))


def menu(rid, filters=None):
    with transaction() as conn:
        r = restaurant(rid, db.profile(conn))
    result = search(filters or Filters(open_only=False), rid)
    return Menu(
        restaurant_id=rid,
        name=r["name"],
        is_open=r["is_open"],
        dishes=result.restaurants[0].matches if result.restaurants else [],
    )


def snapshot(conn, quantities=None, max_total=None):
    p = db.profile(conn)
    if quantities is None:
        quantities = contents(conn)
    lines = []
    r = None
    for did, qty in quantities.items():
        if not 1 <= qty <= 50:
            raise Problem("Choose between 1 and 50 portions per dish.")
        d = DISHES.get(did)
        if not d:
            raise Problem("Unknown dish.", 404)
        if r and r["id"] != d["restaurant_id"]:
            raise Problem(
                "Your cart has items from another restaurant. Clear it or swap the last item first."
            )
        r = restaurant(d["restaurant_id"], p)
        if not r["is_open"]:
            raise Problem(f"{r['name']} is closed.")
        if reason := conflict(d, p):
            raise Problem(reason)
        eta = d["prep_minutes"] + travel(r, p)[1]
        lines.append(Line(dish=Dish(**d, eta_minutes=eta), quantity=qty, subtotal=qty * d["price"]))
    total = sum(line.subtotal for line in lines)
    cap = min(p.budget, max_total if max_total is not None else p.budget)
    if total > cap:
        raise Problem(
            f"₹{total:,} exceeds the ₹{cap:,} budget. Choose a smaller order or update your budget first."
        )
    return Cart(
        items=lines,
        total=total,
        budget=p.budget,
        address=p.address,
        city=p.city,
        restaurant_id=r["id"] if r else None,
        restaurant=r["name"] if r else None,
        eta_minutes=max((line.dish.eta_minutes for line in lines), default=0),
    )


def contents(conn):
    return dict(
        conn.execute(
            "SELECT dish_id,quantity FROM cart WHERE uid=? ORDER BY rowid", (actor.get(),)
        ).fetchall()
    )


def view():
    with transaction() as conn:
        return snapshot(conn)


def store(conn, items, max_total=None):
    checked = snapshot(conn, items, max_total)
    db.invalidate(conn)
    conn.execute("DELETE FROM cart WHERE uid=?", (actor.get(),))
    conn.executemany(
        "INSERT INTO cart VALUES(?,?,?)", [(actor.get(), did, q) for did, q in items.items()]
    )
    return checked


def add(req: Add):
    with transaction(True) as conn:
        items = contents(conn)
        if (
            req.restaurant_id
            and DISHES.get(req.dish_id, {}).get("restaurant_id") != req.restaurant_id
        ):
            raise Problem("Dish and restaurant do not match.")
        if req.replace_dish_id:
            if req.replace_dish_id not in items:
                raise Problem("The item to replace is no longer in the cart.")
            del items[req.replace_dish_id]
        items[req.dish_id] = items.get(req.dish_id, 0) + req.quantity
        return store(conn, items, req.max_total)


def edit(dish_id, quantity, max_total=None):
    with transaction(True) as conn:
        items = contents(conn)
        if dish_id not in items:
            raise Problem("That item is no longer in your cart.", 404)
        if quantity:
            items[dish_id] = quantity
        else:
            del items[dish_id]
        return store(conn, items, max_total)


def clear():
    with transaction(True) as conn:
        return store(conn, {})


def preview():
    with transaction(True) as conn:
        cart = snapshot(conn)
        if not cart.items:
            raise Problem("Your cart is empty.")
        code = secrets.token_urlsafe(32)
        expires = db.now() + TTL
        conn.execute(
            "INSERT OR REPLACE INTO previews VALUES(?,?,?,?,NULL)",
            (actor.get(), db.digest(code), db.digest(cart.model_dump_json()), expires),
        )
        large = cart.total > LARGE
        return Preview(
            **cart.model_dump(),
            confirmation_id=code,
            expires_at=expires,
            requires_second_confirmation=large,
            message="Show the full cart and wait for explicit confirmation."
            + (" Above ₹2,000, ask again after the first confirmation." if large else ""),
        )


def place(req: Confirm):
    with transaction(True) as conn:
        uid = actor.get()
        row = conn.execute("SELECT * FROM previews WHERE uid=?", (uid,)).fetchone()
        if (
            not row
            or row["expires"] <= db.now()
            or not secrets.compare_digest(row["digest"], db.digest(req.confirmation_id))
        ):
            raise Problem("Confirmation is invalid or expired. Preview your cart again.", 409)
        cart = snapshot(conn)
        if not cart.items or row["cart_hash"] != db.digest(cart.model_dump_json()):
            raise Problem("Your cart changed. Preview it again.", 409)
        if cart.total > LARGE:
            if not row["second"]:
                code = secrets.token_urlsafe(32)
                conn.execute("UPDATE previews SET second=? WHERE uid=?", (db.digest(code), uid))
                return Checkout(
                    challenge=Challenge(
                        second_confirmation_id=code,
                        total=cart.total,
                        message=f"₹{cart.total:,} is above ₹2,000. Ask for a second explicit yes before placing this order.",
                    )
                )
            if not req.second_confirmation_id or not secrets.compare_digest(
                row["second"], db.digest(req.second_confirmation_id)
            ):
                raise Problem(
                    "Second confirmation required. Preview again if you lost the second ID.", 409
                )
        oid = "TG-" + secrets.token_hex(6).upper()
        conn.execute(
            "INSERT INTO orders(id,uid,snapshot,created_at) VALUES(?,?,?,?)",
            (oid, uid, cart.model_dump_json(), db.now()),
        )
        store(conn, {})
        return Checkout(order=read_order(conn, oid))


def order_from_row(row):
    stage = min(4, max(0, (db.now() - row["created_at"]) // STEP))
    status = "CANCELLED" if row["cancelled"] else STAGES[stage]
    return Order(
        **json.loads(row["snapshot"]),
        order_id=row["id"],
        status=status,
        created_at=row["created_at"],
        can_cancel=status in ("PLACED", "ACCEPTED"),
    )


def read_order(conn, oid):
    row = conn.execute("SELECT * FROM orders WHERE uid=? AND id=?", (actor.get(), oid)).fetchone()
    if not row:
        raise Problem("Order not found.", 404)
    return order_from_row(row)


def track(oid):
    with transaction() as conn:
        return read_order(conn, oid)


def history():
    with transaction() as conn:
        return [
            order_from_row(row)
            for row in conn.execute(
                "SELECT * FROM orders WHERE uid=? ORDER BY created_at DESC,rowid DESC LIMIT 30",
                (actor.get(),),
            )
        ]


def cancel(oid):
    with transaction(True) as conn:
        order = read_order(conn, oid)
        if not order.can_cancel:
            raise Problem("Only placed or accepted orders can be cancelled.", 409)
        conn.execute("UPDATE orders SET cancelled=1 WHERE uid=? AND id=?", (actor.get(), oid))
        return read_order(conn, oid)
