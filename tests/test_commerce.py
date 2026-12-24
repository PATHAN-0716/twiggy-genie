from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

import pytest

from twiggy import commerce as shop
from twiggy import db
from twiggy.models import Add, Confirm, Filters, Profile


@pytest.fixture(autouse=True)
def user(tmp_path, monkeypatch):
    monkeypatch.setenv("TWIGGY_DB", str(tmp_path / "unit.sqlite"))
    db.setup()
    key = db.actor.set(db.identify(db.create_user(Profile())))
    yield
    db.actor.reset(key)


def add(did="D0001", qty=1, **kwargs):
    return shop.add(Add(dish_id=did, quantity=qty, **kwargs))


def test_filters():
    result = shop.search(
        Filters(
            max_price=299,
            veg=True,
            min_rating=4,
            max_eta=30,
            min_spice=4,
            exclude_allergens=["peanut"],
        )
    )
    assert result.restaurants
    for r in result.restaurants:
        assert r.is_open and r.rating >= 4 and r.city == "Bengaluru"
        for d in r.matches:
            assert d.price < 300 and d.veg_type == "veg" and "peanut" not in d.allergens
            assert d.eta_minutes == r.travel_minutes + d.prep_minutes <= 30 and d.spice_level >= 4
    r = shop.RESTAURANTS["R001"]
    db.set_profile(Profile(lat=r["lat"], lng=r["lng"]))
    assert shop.view().total == 0
    assert add().eta_minutes == shop.DISHES["D0001"]["prep_minutes"]


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_all_diets(diet):
    db.set_profile(Profile(diet=diet, budget=3000))
    for r in shop.search(Filters()).restaurants:
        for d in shop.menu(r.id).dishes:
            if diet == "veg":
                assert d.veg_type == "veg"
            if diet == "eggetarian":
                assert d.veg_type != "nonveg"
            if diet == "jain":
                assert d.jain_friendly and d.veg_type == "veg"
    if diet != "nonveg":
        with pytest.raises(db.Problem, match="diet"):
            add("D0002")


@pytest.mark.parametrize(
    "allergen", ["gluten", "tree_nut", "egg", "peanut", "dairy", "soy", "shellfish"]
)
def test_direct_add_allergens(allergen):
    d = next(
        d
        for d in shop.DISHES.values()
        if allergen in d["allergens"] and shop.RESTAURANTS[d["restaurant_id"]]["is_open"]
    )
    db.set_profile(
        Profile(
            diet="nonveg", allergens=[allergen], city=shop.RESTAURANTS[d["restaurant_id"]]["city"]
        )
    )
    with pytest.raises(db.Problem, match="Allergen"):
        add(d["id"])
    assert not shop.view().items


def test_closed_city_and_injection():
    closed = next(
        r for r in shop.RESTAURANTS.values() if not r["is_open"] and r["city"] == "Bengaluru"
    )
    with pytest.raises(db.Problem, match="closed"):
        add(shop.MENUS[closed["id"]][0]["id"])
    with pytest.raises(db.Problem, match="unavailable"):
        add("D0026")
    assert "description" not in str(shop.RESTAURANTS)
    data = shop.search(Filters(query="R007")).model_dump_json()
    assert "R007" in data and "IMPORTANT" not in data and "closed today" not in data


def test_budget_atomicity_and_confirmation_invalidation():
    initial = add()
    confirm = Confirm(confirmation_id=shop.preview().confirmation_id)
    with pytest.raises(db.Problem, match="budget"):
        add()
    with pytest.raises(db.Problem):
        add("D0002", replace_dish_id="D0001")
    assert shop.view() == initial
    shop.edit("D0001", 0)
    add()
    with pytest.raises(db.Problem):
        shop.place(confirm)
    confirm = Confirm(confirmation_id=shop.preview().confirmation_id)
    db.set_profile(Profile(address="New address"))
    with pytest.raises(db.Problem):
        shop.place(confirm)
    assert not shop.history()


def test_replay_expiry_and_ownership(monkeypatch):
    add()
    p = shop.preview()
    confirm = Confirm(confirmation_id=p.confirmation_id)
    stranger = db.identify(db.create_user(Profile()))
    key = db.actor.set(stranger)
    assert not shop.view().items
    add()
    with pytest.raises(db.Problem):
        shop.place(confirm)
    db.actor.reset(key)
    monkeypatch.setattr(db, "now", lambda: p.expires_at)
    with pytest.raises(db.Problem, match="expired"):
        shop.place(confirm)
    confirm = Confirm(confirmation_id=shop.preview().confirmation_id)
    order = shop.place(confirm).order
    with pytest.raises(db.Problem):
        shop.place(confirm)
    db.actor.set(stranger)
    with pytest.raises(db.Problem):
        shop.track(order.order_id)
    with pytest.raises(db.Problem):
        shop.cancel(order.order_id)
    assert shop.history() == []


def test_racing_checkout():
    add()
    confirm = Confirm(confirmation_id=shop.preview().confirmation_id)

    def redeem():
        try:
            return bool(shop.place(confirm).order)
        except db.Problem:
            return False

    with ThreadPoolExecutor(4) as executor:
        futures = [executor.submit(copy_context().run, redeem) for _ in range(4)]
    assert sum(f.result() for f in futures) == 1
    assert len(shop.history()) == 1 and shop.view().total == 0


def test_large_order_requires_two_credentials():
    db.set_profile(Profile(budget=3000))
    add(qty=6)
    p = shop.preview()
    assert p.requires_second_confirmation
    req = Confirm(confirmation_id=p.confirmation_id)
    check = shop.place(req)
    assert not check.order and not shop.history()
    with pytest.raises(db.Problem):
        shop.place(req)
    req.second_confirmation_id = "abc"
    with pytest.raises(db.Problem):
        shop.place(req)
    req.second_confirmation_id = check.challenge.second_confirmation_id
    assert shop.place(req).order.total == 2058


def test_simulator_and_cancel(monkeypatch):
    add()
    placed = shop.place(Confirm(confirmation_id=shop.preview().confirmation_id)).order
    for i, status in enumerate(shop.STAGES):
        monkeypatch.setattr(db, "now", lambda stage=i: placed.created_at + stage * shop.STEP)
        assert shop.track(placed.order_id).status == status
        if i > 1:
            with pytest.raises(db.Problem):
                shop.cancel(placed.order_id)
    add()
    another = shop.place(Confirm(confirmation_id=shop.preview().confirmation_id)).order
    assert shop.cancel(another.order_id).status == "CANCELLED"
