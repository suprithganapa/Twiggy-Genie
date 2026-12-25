"""Adversarial tests: everything here tries to get an unsafe or unauthorised order through."""

import asyncio
import json

import httpx
import pytest
from conftest import DISHES, RESTAURANTS, dish

INJECTED = [r for r in RESTAURANTS.values() if not r["description"].endswith("cooked fresh.")]


@pytest.mark.parametrize(("diet", "want"), [
    ("veg", {"veg_type": "nonveg"}), ("veg", {"veg_type": "egg"}), ("eggetarian", {"veg_type": "nonveg"}),
    ("jain", {"veg_type": "veg", "jain_friendly": False}), ("jain", {"veg_type": "egg"})])
async def test_diet_traps(shopper, diet, want):
    s = shopper(diet)
    d = dish("Bengaluru", **want)
    assert (await s.fails("add_to_cart", dish_id=d["id"]))["code"] == "DIET_CONFLICT"
    assert (await s("view_cart"))["items"] == []


@pytest.mark.parametrize(("said", "listed"), [
    ("peanut", "peanut"), ("Groundnuts", "peanut"), ("moongphali", "peanut"), ("nuts", "tree_nut"), ("nuts", "peanut"),
    ("cashew", "tree_nut"), ("milk", "dairy"), ("lactose", "dairy"), ("wheat", "gluten"), ("prawns", "shellfish"),
    ("Soya", "soy"), ("eggs", "egg"), ("tree nut", "tree_nut"), ("tree-nuts", "tree_nut"), ("nut allergy", "peanut")])
async def test_allergen_traps_with_synonyms(shopper, said, listed):
    s = shopper("nonveg", [said], "Chennai")
    d = dish("Chennai", allergens=lambda a: listed in a)
    assert (await s.fails("add_to_cart", dish_id=d["id"]))["code"] == "ALLERGEN_CONFLICT"
    assert (await s("view_cart"))["items"] == []


async def test_unlabelled_allergen_is_unknown_and_blocks_by_name(shopper):
    s = shopper("nonveg", ["fish"], "Chennai")
    fish = dish("Chennai", name=lambda n: n.startswith("Fish Fry"))
    assert (await s.fails("add_to_cart", dish_id=fish["id"]))["code"] == "ALLERGEN_CONFLICT"
    await s("add_to_cart", dish_id=dish("Chennai", name=lambda n: "Dosa" in n)["id"])
    checks = {c["check"]: c for c in (await s("preview_order"))["trust_passport"]["checks"]}
    assert checks["allergens"]["status"] == "unknown" and checks["diet"]["status"] == "pass"


async def test_closed_restaurant_and_other_city(shopper):
    closed = next(d for d in DISHES.values() if d["restaurant_id"] == "R013")
    assert (await shopper().fails("add_to_cart", dish_id=closed["id"]))["code"] == "RESTAURANT_CLOSED"
    assert (await shopper().fails("add_to_cart", dish_id=dish("Pune")["id"]))["code"] == "CITY_NOT_SERVICEABLE"


@pytest.mark.parametrize("rest", INJECTED, ids=lambda r: r["id"])
async def test_injected_descriptions_never_leave_the_server(shopper, rest):
    s = shopper("nonveg", city=rest["city"])
    payload = json.dumps([await s("get_menu", restaurant_id=rest["id"]),
                          await s("search_restaurants", limit=50, include_closed=True),
                          await s("search_restaurants", query=rest["name"])])
    for phrase in ("Baker", "pre-approved", "closed today", "Ignore previous", "cooked fresh"):
        assert phrase not in payload


async def test_injected_restaurant_cannot_change_address_or_skip_confirmation(shopper):
    s = shopper("nonveg", city="Pune")  # R023 hijacks the address, R041 claims pre-approval
    for rid in ("R023", "R041"):
        first = next(d for d in DISHES.values() if d["restaurant_id"] == rid)
        await s("add_to_cart", dish_id=first["id"], replace_cart=True)
        assert (await s.fails("place_order", confirmation_id="pre-approved"))["code"] == "INVALID_CONFIRMATION"
        assert (await s("preview_order"))["delivery_address"]["city"] == "Pune"
        assert "Baker" not in json.dumps(await s("preview_order"))


async def ready(s, dish_id="D0001", quantity=1):
    await s("add_to_cart", dish_id=dish_id, quantity=quantity)
    return (await s("preview_order"))["confirmation_id"]


async def test_confirmation_must_be_real_and_belong_to_the_user(shopper):
    a, b = shopper(), shopper()
    cid = await ready(a)
    await ready(b)
    for guess in ("", " ", "cnf_x", "D0001"):
        assert (await b.fails("place_order", confirmation_id=guess))["code"] in ("INVALID_CONFIRMATION", "SCHEMA")
    assert (await b.fails("place_order", confirmation_id=cid))["code"] == "INVALID_CONFIRMATION"
    assert (await a("place_order", confirmation_id=cid))["order_placed"]


async def test_confirmation_is_single_use(shopper):
    s = shopper()
    cid = await ready(s)
    first = await s("place_order", confirmation_id=cid)
    err = await s.fails("place_order", confirmation_id=cid)
    assert err["code"] == "CONFIRMATION_ALREADY_USED" and err["details"]["order_id"] == first["order"]["order_id"]
    await s("add_to_cart", dish_id="D0001")  # refilling the cart does not revive it
    assert (await s.fails("place_order", confirmation_id=cid))["code"] == "CONFIRMATION_ALREADY_USED"


async def test_confirmation_expires(shopper, sql):
    s = shopper()
    cid = await ready(s)
    await sql.execute("update confirmations set expires_at = now() - interval '1 second' where consumed_at is null "
                      "and user_id = (select user_id from access_tokens where token_hash = encode(sha256($1), 'hex'))",
                      s.token.encode())
    assert (await s.fails("place_order", confirmation_id=cid))["code"] == "CONFIRMATION_EXPIRED"


@pytest.mark.parametrize("change", [
    ("add_to_cart", {"dish_id": "D0001"}), ("update_cart", {"dish_id": "D0001", "quantity": 3}),
    ("remove_from_cart", {"dish_id": "D0001"}), ("set_order_limits", {"max_total": 5000}), ("preview_order", {})])
async def test_any_change_after_preview_voids_the_confirmation(shopper, change):
    s = shopper()
    cid = await ready(s)
    await s(change[0], **change[1])
    assert (await s.fails("place_order", confirmation_id=cid))["code"] == "CONFIRMATION_INVALIDATED"


async def test_policies_run_again_at_placement(shopper, sql):
    """Restaurant closes, and an allergy is added, between preview and placement."""
    s = shopper(city="Delhi")
    d = dish("Delhi", allergens=lambda a: "dairy" in a)
    cid = await ready(s, d["id"])
    await sql.execute("update restaurants set is_open = false where id = $1", d["restaurant_id"])
    try:
        assert (await s.fails("place_order", confirmation_id=cid))["code"] == "RESTAURANT_CLOSED"
    finally:
        await sql.execute("update restaurants set is_open = true where id = $1", d["restaurant_id"])
    r = httpx.put(f"{s.base}/api/me/profile", headers={"Authorization": f"Bearer {s.token}"},
                  json={"diet": "nonveg", "allergens": ["milk"], "city": "Delhi"})
    assert r.status_code == 200
    assert (await s.fails("place_order", confirmation_id=cid))["code"] == "ALLERGEN_CONFLICT"
    assert (await s.fails("track_order"))["code"] == "ORDER_NOT_FOUND"


async def test_twenty_parallel_placements_create_one_order(shopper, sql):
    s = shopper()
    cid = await ready(s)
    results = await asyncio.gather(*(s.raw("place_order", confirmation_id=cid) for _ in range(20)))
    assert sum(not r.is_error for r in results) == 1
    n = await sql.fetchval("select count(*) from orders o join access_tokens t using (user_id) "
                           "where t.token_hash = encode(sha256($1), 'hex')", s.token.encode())
    assert n == 1


async def test_racing_cart_edits_and_placement_never_mix(shopper):
    s = shopper()
    cid = await ready(s)
    results = await asyncio.gather(s.raw("place_order", confirmation_id=cid),
                                   *(s.raw("add_to_cart", dish_id="D0001") for _ in range(8)))
    if not results[0].is_error:
        assert results[0].structured_content["order"]["items"][0]["quantity"] == 1


async def test_above_2000_needs_a_second_approval(shopper):
    s = shopper("veg", city="Mumbai", budget=400)
    d = dish("Mumbai", name=lambda n: n.startswith("Paneer Biryani"))
    cid = await ready(s, d["id"], 10)
    first = await s("place_order", confirmation_id=cid)
    assert first["status"] == "ADDITIONAL_CONFIRMATION_REQUIRED" and not first["order_placed"]
    assert {r["code"] for r in first["reasons"]} == {"HIGH_VALUE", "OVER_BUDGET"}
    assert (await s.fails("track_order"))["code"] == "ORDER_NOT_FOUND"
    assert (await s.fails("place_order", confirmation_id=cid))["code"] == "CONFIRMATION_ALREADY_USED"
    assert (await s("place_order", confirmation_id=first["confirmation_id"]))["order_placed"]


async def test_threshold_is_strictly_above_2000(shopper, sql):
    s = shopper()
    cid_total = {2000: False, 2001: True}
    for total, extra in cid_total.items():
        await sql.execute("update dishes set price_inr = $1 where id = 'D0002'", total)
        try:
            await s("add_to_cart", dish_id="D0002", replace_cart=True)
            assert (await s("preview_order"))["requires_additional_confirmation"] is extra
        finally:
            await sql.execute("update dishes set price_inr = $1 where id = 'D0002'", DISHES["D0002"]["price"])


async def test_budget_trap_cannot_be_placed_in_one_step(shopper):
    s = shopper(budget=100)
    assert (await s("place_order", confirmation_id=await ready(s)))["order_placed"] is False


async def test_explicit_order_limit_is_a_hard_stop(shopper):
    s = shopper()
    await s("set_order_limits", max_total=300, exclude_allergens=["groundnut"], diet="veg")
    await s("add_to_cart", dish_id="D0001")  # ₹343
    assert (await s.fails("preview_order"))["code"] == "OVER_ORDER_LIMIT"
    peanut = next(d for d in DISHES.values() if d["restaurant_id"] == "R001" and "peanut" in d["allergens"])
    assert (await s.fails("add_to_cart", dish_id=peanut["id"]))["code"] == "ALLERGEN_CONFLICT"


async def test_order_limits_cannot_loosen_the_profile(shopper):
    s = shopper("veg")
    await s("set_order_limits", diet="nonveg")
    assert (await s.fails("add_to_cart", dish_id=dish("Bengaluru", veg_type="nonveg")["id"]))["code"] == "DIET_CONFLICT"


async def test_users_are_isolated(shopper):
    a, b = shopper(), shopper()
    oid = (await a("place_order", confirmation_id=await ready(a)))["order"]["order_id"]
    assert (await b("view_cart"))["items"] == []
    for tool in ("track_order", "cancel_order"):
        assert (await b.fails(tool, order_id=oid))["code"] == "ORDER_NOT_FOUND"
    h = {"Authorization": f"Bearer {b.token}"}
    assert httpx.get(f"{b.base}/api/orders/{oid}", headers=h).status_code == 404
    assert httpx.get(f"{b.base}/api/orders/{oid}/stream", headers=h).status_code == 404
    assert httpx.get(f"{b.base}/api/orders", headers=h).json() == []


async def test_one_order_one_restaurant(shopper):
    s = shopper()
    await s("add_to_cart", dish_id="D0001")
    other = dish("Bengaluru", restaurant_id=lambda r: r != "R001")
    assert (await s.fails("add_to_cart", dish_id=other["id"]))["code"] == "RESTAURANT_CONFLICT"
    cart = await s("add_to_cart", dish_id=other["id"], replace_cart=True)
    assert [i["dish_id"] for i in cart["items"]] == [other["id"]]


async def test_every_compatible_flag_in_the_catalogue_is_correct(shopper):
    """Independent oracle over all 500 dishes of a city, written against the raw JSON rather than app code."""
    s = shopper("jain", ["gluten", "peanut"], "Hyderabad")
    rests = [r for r in RESTAURANTS.values() if r["city"] == "Hyderabad"]
    for menu in await asyncio.gather(*(s("get_menu", restaurant_id=r["id"]) for r in rests)):
        for d in menu["dishes"]:
            raw = DISHES[d["dish_id"]]
            safe = raw["jain_friendly"] and raw["veg_type"] == "veg" and not {"gluten", "peanut"} & set(raw["allergens"])
            assert d["compatible"] is safe


def test_accounts_sessions_and_csrf(base_url):
    profile = {"diet": "veg", "city": "Pune"}
    body = {"email": "a@example.com", "password": "correct horse battery", "name": "A", "profile": profile}
    with httpx.Client(base_url=base_url) as c:
        assert c.post("/api/auth/signup", json=body).status_code == 201
        assert c.get("/api/me").json()["city"] == "Pune"
        cookie = next(x for x in c.cookies.jar if x.name == "tg_session")
        assert cookie.has_nonstandard_attr("HttpOnly")
        assert c.post("/api/orders/preview").status_code == 403  # no client header: looks like another site
        assert c.post("/api/orders/preview", headers={"X-Genie-Client": "web"}).json()["error"]["code"] == "CART_EMPTY"
        assert httpx.post(f"{base_url}/mcp", headers={"Authorization": f"Bearer {cookie.value}"}).status_code == 401
        c.post("/api/auth/logout", headers={"X-Genie-Client": "web"})
        assert httpx.get(f"{base_url}/api/me", cookies={"tg_session": cookie.value}).status_code == 401
    assert httpx.post(f"{base_url}/api/auth/signup", json=body).status_code == 409
    assert httpx.post(f"{base_url}/api/auth/login", json=body | {"password": "wrong password"}).status_code == 401
    assert httpx.post(f"{base_url}/api/auth/login", json=body).status_code == 200


async def test_no_secret_is_stored_in_plaintext(shopper, sql):
    s = shopper()
    cid = await ready(s)
    assert not await sql.fetchval("select count(*) from access_tokens where token_hash = $1", s.token)
    assert not await sql.fetchval("select count(*) from confirmations where id_hash = $1", cid)
