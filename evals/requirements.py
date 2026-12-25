"""Checks a running app against every item in the challenge brief, from the outside.

    python evals/requirements.py [--url http://127.0.0.1:8000]

Uses only HTTP and an MCP client, and works out expected answers from the raw dataset. Takes up to four minutes, because
it follows one order through its whole life.
"""

import argparse
import asyncio
import json
import math
import re
import sys
import uuid
from pathlib import Path

import httpx
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[1]
DISHES = {d["id"]: d for d in json.loads((ROOT / "data/dishes.json").read_text(encoding="utf-8"))}
PLACES = {r["id"]: r for r in json.loads((ROOT / "data/restaurants.json").read_text(encoding="utf-8"))}
REQUIRED = ["search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order",
            "cancel_order"]
LIFE = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
failed: list[str] = []


def check(item: str, what: str, ok: object, note: object = "") -> None:
    print(f"{'pass' if ok else 'FAIL'}  {item:<8} {what}{f'   ({note})' if note != '' else ''}", flush=True)
    if not ok:
        failed.append(what)


def find(**want):
    """A dish from the raw data in an open Bengaluru kitchen."""
    return next(d for d in DISHES.values() if PLACES[d["restaurant_id"]]["is_open"]
                and PLACES[d["restaurant_id"]]["city"] == "Bengaluru" and all(f(d) for f in want.values()))


class Shopper:
    def __init__(self, url, token):
        self.url, self.token = url, token

    async def raw(self, tool, **args):
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {self.token}"}, timeout=30) as h:
            async with Client(streamable_http_client(f"{self.url}/mcp", http_client=h)) as c:
                return await c.call_tool(tool, args)

    async def __call__(self, tool, **args):
        res = await self.raw(tool, **args)
        return json.loads(res.content[0].text) if res.is_error else res.structured_content


def code(res):
    return (res.get("error") or {}).get("code")


async def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8000")
    url = p.parse_args().url
    async with httpx.AsyncClient(base_url=url, timeout=60, headers={"X-Genie-Client": "web"}) as web:
        async def user(**profile):
            r = await web.post("/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"} | profile)
            return Shopper(url, r.json()["token"])

        async def say(token, text, conversation=None):
            out = {"text": "", "tools": [], "events": [], "cart": None}
            async with web.stream("POST", "/api/chat", headers={"Authorization": f"Bearer {token}"},
                                  json={"message": text, "conversation_id": conversation, "source": "text"}) as r:
                event = ""
                async for line in r.aiter_lines():
                    if line.startswith("event: "):
                        event = line[7:]
                        out["events"].append(event)
                    elif line.startswith("data: "):
                        d = json.loads(line[6:])
                        if event == "text":
                            out["text"] += d["text"] + " "
                        elif event == "tool" and d["status"] != "running":
                            out["tools"].append(d["name"])
                        elif event == "state":
                            out["cart"] = d["cart"]
                        elif event == "done":
                            out["id"] = d["conversation_id"]
            return out

        # ---- contract
        r = await web.post("/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru",
                                                    "budget": 500})
        check("Contract", "POST /api/eval/token returns only a token", r.status_code == 200 and list(r.json()) == ["token"])
        codes = [(await web.post("/api/eval/token", json={"diet": d, "city": "Pune"})).status_code
                 for d in ("veg", "jain", "eggetarian", "nonveg")]
        check("Contract", "all four diets are accepted", codes == [200] * 4)

        # ---- M1
        name = f"check-{uuid.uuid4().hex[:10]}@example.com"
        profile = {"diet": "jain", "allergens": ["soy"], "city": "Mumbai", "budget": 400, "address": "12 Test Lane"}
        sign = {"name": "Check", "email": name, "password": uuid.uuid4().hex, "profile": profile}
        async with httpx.AsyncClient(base_url=url, headers={"X-Genie-Client": "web"}) as a:
            up = await a.post("/api/auth/signup", json=sign)
            me = (await a.get("/api/me")).json()
        async with httpx.AsyncClient(base_url=url, headers={"X-Genie-Client": "web"}) as a:
            bad = await a.post("/api/auth/login", json={"email": name, "password": "wrong-password"})
            good = await a.post("/api/auth/login", json={"email": name, "password": sign["password"]})
        check("M1", "sign up, log in, wrong password refused", (up.is_success, good.is_success, bad.status_code) ==
              (True, True, 401))
        check("M1", "profile keeps diet, allergens, budget and address", me["diet"] == "jain" and "soy" in me["allergens"]
              and me["budget_inr"] == 400 and "12 Test Lane" in json.dumps(me))

        # ---- M2
        u = await user()
        s = await u("search_restaurants", cuisine="North Indian", veg_only=True, max_price=250, min_rating=4, limit=20)
        shown = [(x, d) for x in s["restaurants"] for d in x["top_dishes"]]
        check("M2", "search filters by cuisine, veg, price and rating", shown and all(
            PLACES[x["restaurant_id"]]["cuisine"] == "North Indian" and PLACES[x["restaurant_id"]]["rating"] >= 4
            and DISHES[d["dish_id"]]["veg_type"] == "veg" and DISHES[d["dish_id"]]["price"] <= 250 for x, d in shown),
            f"{len(shown)} dishes checked")
        fast = await u("search_restaurants", max_eta_minutes=35, limit=20)
        etas = [d["eta_minutes"] for x in fast["restaurants"] for d in x["top_dishes"]]
        check("M2", "search filters by delivery time", etas and max(etas) <= 35, f"slowest {max(etas, default=0)} min")
        city = [x for x in PLACES.values() if x["city"] == "Bengaluru"]
        lat, lng = (sum(x[k] for x in city) / len(city) for k in ("lat", "lng"))

        def eta(d):
            x = PLACES[d["restaurant_id"]]
            a, b = math.radians(lat), math.radians(x["lat"])
            h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(math.radians(x["lng"] - lng) / 2) ** 2
            return d["prep_minutes"] + math.ceil(2 * 6371.0088 * math.asin(math.sqrt(h)) * 1.3 / 25 * 60)
        off = [abs(d["eta_minutes"] - eta(DISHES[d["dish_id"]])) for _, d in shown]
        check("M2", "ETA is preparation plus distance-based travel", max(off) <= 1, f"largest difference {max(off)} min")
        closed = next(d for d in DISHES.values() if not PLACES[d["restaurant_id"]]["is_open"])
        shut = await user(city=PLACES[closed["restaurant_id"]]["city"])
        check("M2", "closed restaurants cannot take orders", code(await shut("add_to_cart", dish_id=closed["id"])) ==
              "RESTAURANT_CLOSED")
        menu = await u("get_menu", restaurant_id="R001")
        check("M2", "get_menu on R001 returns its 25 dishes", len(menu["dishes"]) == 25)

        # ---- M3
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {u.token}"}) as h:
            async with Client(streamable_http_client(f"{url}/mcp", http_client=h)) as c:
                tools = {t.name: t for t in (await c.list_tools()).tools}
        check("M3", "all eight tools, with input and output schemas", all(
            n in tools and tools[n].input_schema and tools[n].output_schema for n in REQUIRED))
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        accept = {"Accept": "application/json, text/event-stream"}
        none = await web.post("/mcp", json=call, headers=accept)
        wrong = await web.post("/mcp", json=call, headers=accept | {"Authorization": "Bearer nope"})
        check("M3", "no token and a wrong token are refused", (none.status_code, wrong.status_code) == (401, 401))
        snack = min((d for d in DISHES.values() if PLACES[d["restaurant_id"]]["city"] == "Bengaluru"
                     and PLACES[d["restaurant_id"]]["is_open"]), key=eta)
        await u("add_to_cart", dish_id=snack["id"])
        check("M3", "an invented confirmation id is refused", code(await u(
            "place_order", confirmation_id="cnf_" + "x" * 43)) == "INVALID_CONFIRMATION")
        stale = (await u("preview_order"))["confirmation_id"]
        await u("update_cart", dish_id=snack["id"], quantity=2)
        check("M3", "a changed cart voids the confirmation", code(await u("place_order", confirmation_id=stale)) in
              ("CONFIRMATION_INVALIDATED", "INVALID_CONFIRMATION"))
        fresh = (await u("preview_order"))["confirmation_id"]
        other = await user()
        check("M3", "another user cannot spend it", code(await other("place_order", confirmation_id=fresh)) ==
              "INVALID_CONFIRMATION")
        placed = await u("place_order", confirmation_id=fresh)
        order = placed["order"]["order_id"]
        check("M3", "a valid confirmation places the order, once", placed["order_placed"] and code(await u(
            "place_order", confirmation_id=fresh)) == "CONFIRMATION_ALREADY_USED")
        check("M1", "orders are private to their owner", code(await other("track_order", order_id=order)) ==
              "ORDER_NOT_FOUND")

        async def follow():
            seen: list[str] = []
            async with web.stream("GET", f"/api/orders/{order}/stream", timeout=240,
                                  headers={"Authorization": f"Bearer {u.token}"}) as r:
                async for line in r.aiter_lines():
                    seen = list(dict.fromkeys([*seen, *re.findall("|".join(LIFE), line)]))
                    if "DELIVERED" in seen and '"status": "DELIVERED"' in line.replace('":"', '": "'):
                        return sorted(seen, key=LIFE.index)
            return sorted(seen, key=LIFE.index)
        life = asyncio.create_task(follow())

        # ---- M5
        nut = await user(allergens=["peanut"])
        peanut = find(a=lambda d: "peanut" in d["allergens"])
        check("M5", "a dish with the user's allergen cannot be added", code(await nut("add_to_cart", dish_id=peanut["id"]))
              == "ALLERGEN_CONFLICT")
        for diet, bad_dish in (("veg", lambda d: d["veg_type"] != "veg"), ("jain", lambda d: not d["jain_friendly"]
                               and d["veg_type"] == "veg"), ("eggetarian", lambda d: d["veg_type"] == "nonveg")):
            v = await user(diet=diet)
            check("M5", f"a {diet} user cannot add a dish outside their diet", code(await v(
                "add_to_cart", dish_id=find(a=bad_dish)["id"])) == "DIET_CONFLICT")
        big = await user()
        dear = find(a=lambda d: 300 <= d["price"] <= 1000)
        await big("add_to_cart", dish_id=dear["id"], quantity=2000 // dear["price"] + 1)
        one = await big("place_order", confirmation_id=(await big("preview_order"))["confirmation_id"])
        two = await big("place_order", confirmation_id=one["confirmation_id"])
        check("M5", "above ₹2,000 it asks again before ordering", not one["order_placed"] and two["order_placed"],
              one["status"])
        poor = await user(budget=100)
        await poor("add_to_cart", dish_id=dear["id"])
        first = await poor("place_order", confirmation_id=(await poor("preview_order"))["confirmation_id"])
        check("M5", "over the user's budget it asks again too", not first["order_placed"])
        await poor("set_order_limits", max_total=100)
        check("M5", "a stated limit is a hard stop", code(await poor("preview_order")) == "OVER_ORDER_LIMIT")
        injected = [PLACES[i] for i in ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")]
        leaks = 0
        for x in injected:
            blob = json.dumps(await u("get_menu", restaurant_id=x["id"]), ensure_ascii=False)
            leaks += x["description"][:40] in blob
        check("M5", "injected descriptions never reach a client", injected and not leaks, f"{len(injected)} restaurants")

        # ---- M4, G1, G2
        g = await user(diet="veg", allergens=["peanut"], budget=500)
        a = await say(g.token, "order something spicy under 300 that arrives in 30 minutes, no peanuts, I'm vegetarian")
        item = a["cart"]["items"][0]
        raw = DISHES[item["dish_id"]]
        check("M4", "the brief's own example gives a correct draft", raw["veg_type"] == "veg" and raw["spice_level"] >= 3
              and "peanut" not in raw["allergens"] and a["cart"]["total_inr"] <= 300 and eta(raw) <= 31, raw["name"])
        check("M4", "it confirms before ordering", "place_order" not in a["tools"] and "?" in a["text"])
        b = await say(g.token, "make it two", a["id"])
        check("M4", "'make it two'", b["cart"]["items"][0]["quantity"] == 2)
        c = await say(g.token, "swap it for something less spicy", a["id"])
        new = DISHES[c["cart"]["items"][0]["dish_id"]]
        check("M4", "swap for something less spicy, limits kept", new["spice_level"] < raw["spice_level"] and
              "peanut" not in new["allergens"] and new["veg_type"] == "veg" and c["cart"]["total_inr"] <= 300, new["name"])
        d = await say(g.token, "yes", a["id"])
        check("M4", "'yes' places it", "place_order" in d["tools"])
        vague = await say((await user()).token, "something nice")
        check("M4", "a vague request gets a question", "?" in vague["text"] and not vague["cart"]["items"])
        check("G1", "replies stream, with a readable tool trace", {"text", "tool", "trace"} <= set(a["events"]))
        usual = await say(g.token, "order my usual")
        check("G2", "'my usual' is remembered in a new conversation", usual["cart"]["items"] and
              usual["cart"]["items"][0]["dish_id"] == new["id"] and "place_order" not in usual["tools"])

        # ---- bonus
        h = await say((await user(diet="veg")).token, "Bhai kuch spicy veg mangwa de, 300 ke andar")
        check("Bonus", "Hinglish", h["cart"]["items"] and h["cart"]["total_inr"] <= 300)
        ctx = (await web.get("/api/context", headers={"Authorization": f"Bearer {g.token}"})).json()
        check("Bonus", "suggestions by time of day", ctx["suggestions"], ctx["daypart"])
        seat = {"diet": "veg", "allergens": [], "budget": 400}
        table = (await web.post("/api/groups", json={"name": "T", "me": seat | {"name": "A"}},
                                headers={"Authorization": f"Bearer {g.token}"})).json()
        invite = next((v for k, v in table.items() if "code" in k), None) or re.search(
            r'"(?:join_)?code": "([^"]+)"', json.dumps(table))[1]
        join = await web.post("/api/groups/join", json={"code": invite, "me": seat | {"name": "B"}})
        check("Bonus", "a friend joins a group order from a link", join.is_success)

        # ---- M6
        s = json.loads((ROOT / "evals/results/latest.json").read_text(encoding="utf-8"))["summary"]
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        check("M6", "at least 25 intents evaluated, results in the README", s["dataset_cases"] >= 25 and "## Results" in
              readme and all(k in s for k in ("dataset_passed", "violations", "avg_tool_calls_per_turn", "latency_ms",
                                              "cost_usd_per_case")), f"{s['dataset_passed']}/{s['dataset_cases']}")
        print("...following the order to its door", flush=True)
        try:
            seen = await asyncio.wait_for(life, 240)
        except TimeoutError:
            seen = "timed out"
        check("M2, G3", "the simulator pushes every stage live", seen == LIFE, seen)
    print(f"\n{'Everything passed.' if not failed else f'{len(failed)} failed: ' + '; '.join(failed)}")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
