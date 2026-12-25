import asyncio

import httpx
import httpx2
import pytest
from conftest import DISHES, RESTAURANTS
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

REQUIRED = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order",
            "cancel_order"}


async def test_tools_are_listed_with_input_and_output_schemas(shopper):
    s = shopper()
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {s.token}"}) as http:
        async with Client(streamable_http_client(f"{s.base}/mcp", http_client=http)) as c:
            tools = {t.name: t for t in (await c.list_tools()).tools}
    assert REQUIRED <= set(tools)
    for t in tools.values():
        assert t.description and t.input_schema["type"] == "object" and t.output_schema["properties"], t.name
    assert tools["place_order"].input_schema["required"] == ["confirmation_id"]


@pytest.mark.parametrize("header", [{}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic abc"}])
async def test_mcp_rejects_missing_or_bad_tokens(base_url, header):
    r = httpx.post(f"{base_url}/mcp", headers=header, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401 and "www-authenticate" in r.headers


@pytest.mark.parametrize("path", ["/mcp", "/mcp/"])
def test_plain_json_rpc_works_without_a_session(base_url, shopper, path):
    """Older clients and simple scripts: the 2025 handshake, no session header, plain JSON back."""
    h = {"Authorization": f"Bearer {shopper().token}", "Accept": "application/json, text/event-stream"}
    init = httpx.post(base_url + path, headers=h, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}})
    assert init.json()["result"]["serverInfo"]["name"] == "twiggy-genie"
    call = httpx.post(base_url + path, headers=h | {"MCP-Protocol-Version": "2025-06-18"}, json={
        "jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_menu", "arguments":
                                                                      {"restaurant_id": "R001"}}})
    assert len(call.json()["result"]["structuredContent"]["dishes"]) == 25


async def test_full_order_through_a_real_client(shopper):
    s = shopper("veg", ["peanut"], budget=1000)
    menu = await s("get_menu", restaurant_id="R001")
    assert [d["dish_id"] for d in menu["dishes"]] == [d for d in DISHES if DISHES[d]["restaurant_id"] == "R001"]
    cart = await s("add_to_cart", dish_id="D0001", quantity=2)
    assert cart["total_inr"] == 2 * DISHES["D0001"]["price"]
    assert (await s("view_cart"))["items"][0]["quantity"] == 2
    p = await s("preview_order")
    assert p["eta_minutes"] == p["prep_minutes"] + p["travel_minutes"] and p["prep_minutes"] == 10
    placed = await s("place_order", confirmation_id=p["confirmation_id"])
    assert placed["order_placed"] and placed["order"]["status"] == "PLACED"
    oid = placed["order"]["order_id"]
    assert (await s("track_order", order_id=oid))["order_id"] == oid
    assert (await s("view_cart"))["items"] == []
    assert (await s("cancel_order", order_id=oid))["status"] == "CANCELLED"


async def test_lifecycle_runs_in_order_and_blocks_late_cancellation(shopper):
    s = shopper()
    await s("add_to_cart", dish_id="D0001")
    oid = (await s("place_order", confirmation_id=(await s("preview_order"))["confirmation_id"]))["order"]["order_id"]
    for _ in range(60):
        o = await s("track_order", order_id=oid)
        if o["status"] == "DELIVERED":
            break
        await asyncio.sleep(0.25)
    assert [e["status"] for e in o["timeline"]] == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert [e["at"] for e in o["timeline"]] == sorted(e["at"] for e in o["timeline"])
    assert (await s.fails("cancel_order", order_id=oid))["code"] == "NOT_CANCELLABLE"


async def test_search_filters_agree_with_the_raw_dataset(shopper):
    s = shopper("veg", ["dairy"], "Mumbai")
    out = await s("search_restaurants", cuisine="South Indian", max_price=300, min_rating=3.8, min_spice=1)
    expect = {d["restaurant_id"] for d in DISHES.values()
              if (r := RESTAURANTS[d["restaurant_id"]])["city"] == "Mumbai" and r["is_open"] and r["rating"] >= 3.8
              and r["cuisine"] == "South Indian" and d["price"] <= 300 and d["spice_level"] >= 1
              and d["veg_type"] == "veg" and "dairy" not in d["allergens"]}
    assert expect and {r["restaurant_id"] for r in out["restaurants"]} == expect


async def test_eta_filter_is_prep_plus_travel(shopper):
    out = await shopper()("search_restaurants", max_eta_minutes=25, limit=50)
    assert out["restaurants"]
    for r in out["restaurants"]:
        for d in r["top_dishes"]:
            assert d["eta_minutes"] == DISHES[d["dish_id"]]["prep_minutes"] + r["travel_minutes"] <= 25


@pytest.mark.parametrize(("tool", "args"), [
    ("add_to_cart", {}), ("add_to_cart", {"dish_id": "D0001", "quantity": "lots"}), ("add_to_cart", {"dish_id": 7.5}),
    ("get_menu", {"restaurant_id": ""}), ("place_order", {}), ("search_restaurants", {"max_price": -5})])
async def test_malformed_arguments_are_reported_not_crashed(shopper, tool, args):
    assert (await shopper().fails(tool, **args))["code"] == "SCHEMA"


@pytest.mark.parametrize(("tool", "args", "code"), [
    ("add_to_cart", {"dish_id": "D9999"}, "DISH_NOT_FOUND"), ("get_menu", {"restaurant_id": "R999"},
                                                              "RESTAURANT_NOT_FOUND"),
    ("add_to_cart", {"dish_id": "D0001", "quantity": 0}, "INVALID_QUANTITY"),
    ("add_to_cart", {"dish_id": "D0001", "quantity": -3}, "INVALID_QUANTITY"),
    ("add_to_cart", {"dish_id": "D0001", "quantity": 51}, "INVALID_QUANTITY"),
    ("preview_order", {}, "CART_EMPTY"), ("track_order", {}, "ORDER_NOT_FOUND")])
async def test_structured_errors(shopper, tool, args, code):
    me = shopper()
    assert (await me.raw(tool, **args)).structured_content is None  # strict clients check it against the success schema
    err = await me.fails(tool, **args)
    assert err["code"] == code and err["message"] and "details" in err


@pytest.mark.parametrize("body", [{"diet": "keto"}, {"city": "Atlantis"}, {"budget": -1}, {"diet": "veg", "lat": 999}])
def test_eval_token_validates_the_profile(base_url, body):
    assert httpx.post(f"{base_url}/api/eval/token", json=body).status_code == 422
