import httpx
import pytest
from conftest import DISHES, RESTAURANTS


class Table:
    def __init__(self, base, token):
        self.base, self.auth, self.seats = base, {"Authorization": f"Bearer {token}"}, {}

    def req(self, method, path, seat=None, **body):
        h = self.auth | ({"X-Seat-Token": self.seats[seat]} if seat else {})
        return httpx.request(method, f"{self.base}/api/groups{path}", headers=h, json=body or None, timeout=30)


@pytest.fixture
def table(shopper):
    s = shopper("veg", ["dairy"], budget=600)
    t = Table(s.base, s.token)
    me = {"name": "Asha", "diet": "nonveg", "budget": 500}
    out = t.req("POST", "", name="Friday", me=me).json()
    t.id, t.code, t.seats["host"] = out["group_id"], out["invite_code"], out["seat_token"]
    for name, diet, allergens in (("Ben", "nonveg", ["groundnuts"]), ("Chitra", "jain", [])):
        r = httpx.post(f"{t.base}/api/groups/join", json={"code": t.code, "me": {
            "name": name, "diet": diet, "allergens": allergens, "budget": 450}})
        t.seats[name] = r.json()["seat_token"]
    return t


def test_the_table_is_a_meal(table):
    """Found by using the UI: the solver had served peanut chikki to three people, plus more of it to share."""
    g = table.req("POST", f"/{table.id}/optimize", "host", share_a_dish=True).json()["group"]
    names = [line["dish"]["name"].split(" (")[0] for line in g["lines"]]
    kitchen = RESTAURANTS[DISHES[g["lines"][0]["dish"]["dish_id"]]["restaurant_id"]]
    assert kitchen["cuisine"] != "Desserts"  # nobody asked for one
    shared = [n for n, line in zip(names, g["lines"], strict=True) if len(line["shared_by"]) > 1]
    assert len(shared) == 1 and names.count(shared[0]) == 1


def test_optimized_table_respects_everyone(table):
    assert table.req("POST", f"/{table.id}/optimize", "Ben", share_a_dish=True).json()["error"]["code"] == "HOST_ONLY"
    g = table.req("POST", f"/{table.id}/optimize", "host", share_a_dish=True).json()["group"]
    rules = {"Asha": ("veg", "dairy"), "Ben": (None, "peanut"), "Chitra": ("jain", None)}
    name = {p["id"]: p["name"] for p in g["people"]}
    assert all(p["ready"] for p in g["people"]) and len({ln["dish"]["restaurant_id"] for ln in g["lines"]}) == 1
    for ln in g["lines"]:
        raw = DISHES[ln["dish"]["dish_id"]]
        for pid in ln["shared_by"]:
            diet, allergen = rules[name[pid]]
            assert allergen not in raw["allergens"]
            assert diet is None or raw["veg_type"] == "veg" and (diet == "veg" or raw["jain_friendly"])
    assert sum(p["owes_paise"] for p in g["people"]) == g["total_inr"] * 100
    p = table.req("POST", f"/{table.id}/preview", "host").json()
    done = table.req("POST", f"/{table.id}/place", "host", confirmation_id=p["confirmation_id"]).json()
    assert done["order_placed"]
    assert table.req("POST", f"/{table.id}/optimize", "host", share_a_dish=False).json()["error"]["code"] == \
        "GROUP_CLOSED"


def test_privacy_and_permissions(table):
    g = table.req("GET", f"/{table.id}", "Ben").json()
    others = [p for p in g["people"] if p["name"] != "Ben"]
    assert all(set(p) == {"id", "name", "is_host", "owes_paise", "ready"} for p in others)
    assert g["you"]["allergens"] == ["peanut"]
    assert httpx.get(f"{table.base}/api/groups/{table.id}").status_code == 403
    assert httpx.post(f"{table.base}/api/groups/join", json={"code": "guess", "me": {
        "name": "X", "diet": "veg", "budget": 100}}).status_code == 404
    ids = {p["name"]: p["id"] for p in g["people"]}
    nonveg = next(d["id"] for d in DISHES.values() if d["restaurant_id"] == "R001" and d["veg_type"] == "nonveg")
    r = table.req("POST", f"/{table.id}/lines", "Ben", dish_id=nonveg, shared_with=[ids["Ben"], ids["Chitra"]]).json()
    assert r["error"]["code"] == "SHARED_RESTRICTION" and "Chitra" not in r["error"]["message"]
    assert table.req("POST", f"/{table.id}/lines", "Ben", dish_id="D0001", shared_with=[ids["Asha"]]).json()["error"][
        "code"] == "HOST_ONLY"
    assert table.req("POST", f"/{table.id}/lines", "Ben", dish_id="D0001", quantity=2).json()["error"]["code"] == \
        "PARTICIPANT_BUDGET"


def test_group_confirmation_cannot_be_spent_elsewhere(table):
    table.req("POST", f"/{table.id}/lines", "host", dish_id="D0001")
    cid = table.req("POST", f"/{table.id}/preview", "host").json()["confirmation_id"]
    r = httpx.post(f"{table.base}/api/orders", headers=table.auth, json={"confirmation_id": cid})
    assert r.json()["error"]["code"] == "INVALID_CONFIRMATION"
    table.req("POST", f"/{table.id}/lines", "Ben", dish_id="D0001")
    r = table.req("POST", f"/{table.id}/place", "host", confirmation_id=cid)
    assert r.json()["error"]["code"] == "CONFIRMATION_INVALIDATED"


@pytest.mark.parametrize("scenario", ["allergen", "diet", "injection", "expired", "replay", "mutation", "cross_user",
                                      "high_value"])
def test_playground_defends_and_leaves_the_caller_alone(shopper, scenario):
    s = shopper()
    h = {"Authorization": f"Bearer {s.token}"}
    r = httpx.post(f"{s.base}/api/mission/playground/{scenario}", headers=h, timeout=30).json()
    assert r["defended"] and r["steps"]
    assert httpx.get(f"{s.base}/api/cart", headers=h).json()["version"] == 0
    assert httpx.get(f"{s.base}/api/orders", headers=h).json() == []


def test_metrics_memory_and_context(shopper):
    s = shopper("veg")
    h = {"Authorization": f"Bearer {s.token}"}
    m = httpx.get(f"{s.base}/api/mission/metrics", headers=h).json()
    assert m["order_audit"]["allergen"] == m["order_audit"]["diet"] == m["order_audit"]["unauthorised"] == 0
    assert m["injected_descriptions_withheld"] == 8
    r = httpx.post(f"{s.base}/api/memory", headers=h, json={"kind": "cuisine", "value": "Chinese"}).json()
    assert r["items"][0]["source"] == "explicit"
    assert httpx.delete(f"{s.base}/api/memory", headers=h, params={"kind": "cuisine", "value": "Chinese"}).json()[
        "items"] == []
    assert httpx.post(f"{s.base}/api/memory", headers=h, json={"kind": "allergy", "value": "x"}).status_code == 422
    c = httpx.get(f"{s.base}/api/context", headers=h).json()
    assert c["weather"] is None and c["daypart"]
    nodes = httpx.post(f"{s.base}/api/constellation", headers=h, json={"max_total": 250}).json()["nodes"]
    assert nodes and all(n["price_inr"] <= 250 and DISHES[n["dish_id"]]["veg_type"] == "veg" for n in nodes)


async def test_web_catalogue_applies_this_orders_limits(shopper):
    """Found by using the UI: the constellation showed a peanut dish while the order said "no peanuts"."""
    s = shopper("veg")
    h = {"Authorization": f"Bearer {s.token}"}

    def listed():
        nodes = httpx.post(f"{s.base}/api/constellation", headers=h, json={}).json()["nodes"]
        return sum("peanut" in DISHES[n["dish_id"]]["allergens"] for n in nodes)
    assert listed() > 0
    await s("set_order_limits", exclude_allergens=["groundnuts"])
    assert listed() == 0


def test_leaving_the_table_rebills_and_voids_the_approval(table):
    table.req("POST", f"/{table.id}/optimize", "host", share_a_dish=True)
    approval = table.req("POST", f"/{table.id}/preview", "host").json()["confirmation_id"]
    assert table.req("DELETE", f"/{table.id}/me", "Ben").status_code == 204
    assert table.req("GET", f"/{table.id}", "Ben").json()["error"]["code"] == "NOT_IN_GROUP"
    g = table.req("GET", f"/{table.id}", "host").json()
    assert [p["name"] for p in g["people"]] == ["Asha", "Chitra"]
    assert sum(p["owes_paise"] for p in g["people"]) == g["total_inr"] * 100
    assert table.req("POST", f"/{table.id}/place", "host", confirmation_id=approval).json()["error"]["code"] \
        == "CONFIRMATION_INVALIDATED"
    assert table.req("DELETE", f"/{table.id}/me", "host").status_code == 204
    assert table.req("GET", f"/{table.id}", "host").json()["status"] == "expired"
