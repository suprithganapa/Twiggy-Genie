"""Relevance and choice: a dish has to suit the request before price, speed or rating count, and there is more than one."""

from collections import Counter

import httpx
import pytest
from conftest import DISHES, RESTAURANTS
from test_agent import Chat
from test_optimizer import ANY, VEG, offers

from app.agent.nlu import NO_FIGURES, Turn, combine, is_unsure, parse, sanitize
from app.agent.plan import fold, read
from app.catalog import base_name
from app.optimizer import RELEVANCE, SORTS, WEIGHTS, Craving, browse, optimize
from app.shield import check_dish
from app.suitability import FLOOR, GOALS, KINDS, NEED, OCCASIONS, grade, level, tag, why


@pytest.fixture(scope="module")
def blr():
    return offers("Bengaluru")


def shown(plan):
    return [i for m in [*plan.universes, *plan.recommendations] for i in m["items"]] + plan.more["items"]


# ---- the table ------------------------------------------------------------------------------

def test_every_kind_of_dish_in_the_dataset_is_judged_and_nothing_else():
    assert set(KINDS) == {base_name(d["name"]) for d in DISHES.values()}
    for name, kind in KINDS.items():
        assert all(0 <= n <= 2 for n in kind[:3]) and all(0 <= n <= 3 for n in kind[3:7]), name
        assert kind.high_protein < 2 or kind.protein_from, f"{name} is said to have protein without saying from what"


def test_an_unknown_dish_is_never_called_suitable():
    assert not any(grade("Mystery Stew", o) for o in OCCASIONS) and not any(level("Mystery Stew", g) for g in GOALS)
    assert tag("Mystery Stew", ["light"]) is None and why({"items": [{"name": "Mystery Stew"}]}, ["light"]) == ""


def test_a_reason_is_always_marked_as_an_estimate_and_never_a_number():
    for name in KINDS:
        for g in GOALS:
            said = why({"items": [{"name": name}]}, [g])
            assert "my estimate" in said and "no nutrition figures" in said and not any(c.isdigit() for c in said)


# ---- understanding --------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "want"), [
    ("high-protein dinner under ₹300", {"goals": ["high_protein"], "occasion": "dinner", "max_total": 300, "query": None}),
    ("something light for lunch", {"goals": ["light"], "occasion": "lunch", "max_spice": None}),
    ("light on spice", {"goals": [], "max_spice": 2}), ("nothing too spicy", {"max_spice": 2, "min_spice": None}),
    ("halka khana", {"goals": ["light"], "max_spice": None}), ("protein wala khana", {"goals": ["high_protein"]}),
    ("nothing oily or heavy", {"goals": ["light"]}), ("I'm starving", {"goals": ["filling"]}),
    ("a healthy snack", {"goals": ["healthy"], "occasion": "snack", "cuisine": None}),
    ("shaam ka nashta", {"occasion": "snack"}), ("nashta", {"occasion": "breakfast"}),
    ("lunch under 500 calories", {"max_total": None, "goals": ["light"], "notes": [NO_FIGURES]}),
    ("40g protein under 500", {"max_total": 500, "goals": ["high_protein"], "quantity": None}),
    ("I already had dinner, something sweet", {"occasion": None, "cuisine": "Desserts"}),
    ("a snack, nothing sweet", {"exclude_cuisines": ["Desserts"], "cuisine": None}),
    ("anything but seafood", {"exclude_cuisines": ["Seafood"], "cuisine": None}),
    ("lunch but no rice", {"exclude_words": ["rice", "biryani"], "query": None}),
    ("egg fried rice", {"query": "egg fried rice", "exclude_words": [], "goals": []}),
    ("lunch around 350", {"max_total": 350, "quantity": None}), ("I want to lose weight", {"goals": ["light"], "intent": "order"}),
    ("show me more options", {"intent": "more"}), ("aur dikhao", {"intent": "more"}), ("anything else?", {"intent": "more"}),
    ("show me more options under 200", {"intent": "browse", "max_total": 200}), ("more spicy", {"spice_shift": "more"}),
    ("two more dosas", {"intent": "set_quantity", "quantity_shift": 2}),
])
def test_what_food_is_for_and_like_is_understood(text, want):
    turn = parse(text).model_dump()
    assert {k: turn[k] for k in want} == want


def test_a_meal_name_alone_is_not_enough_to_act_on():
    assert not parse("what should I have for dinner?").has_request and not parse("hungry").has_request
    assert parse("dinner under 300").has_request and parse("light dinner").has_request and parse("breakfast").has_request


def test_the_model_adds_wishes_but_cannot_break_the_reading():
    t = sanitize(Turn.model_validate({"intent": "order", "occasion": "elevenses", "goals": ["low_gi", "light"], "query": "light lunch"}))
    assert (t.occasion, t.goals, t.query) == (None, ["light"], None)
    out = combine(parse("lunch under 500 calories"), sanitize(Turn(intent="order", max_total=500, goals=["healthy"], cuisine="Healthy")))
    assert out.max_total is None and out.goals == ["light", "healthy"] and out.cuisine is None and out.occasion == "lunch"
    assert not is_unsure("lunch, but nothing oily", parse("lunch, but nothing oily"))


def test_a_wish_joins_the_instruction_it_follows():
    turns = fold([t for _, t in read("remove the rice and make it healthier")]).turns
    assert [t.intent for t in turns] == ["remove", "swap"] and turns[1].goals == ["healthy"]


# ---- choosing -------------------------------------------------------------------------------

@pytest.mark.parametrize("occasion", OCCASIONS)
@pytest.mark.parametrize("goal", [None, *GOALS])
def test_nothing_unsuitable_is_shown_however_cheap_or_fast(blr, occasion, goal):
    plan = optimize(blr, VEG, Craving(occasion=occasion, goals=(goal,) if goal else (), max_total=400), more=12)
    for i in shown(plan):
        assert grade(i["name"], occasion) and (not goal or level(i["name"], goal) >= NEED[goal]), i["name"]
        assert i["price_inr"] <= 400 and i["veg_type"] == "veg" and "peanut" not in i["allergens"]
    assert plan.feasible or plan.negotiation


def test_the_reported_request(blr):
    c = Craving(occasion="dinner", goals=("high_protein",), max_total=300)
    plan = optimize(blr, VEG, c, more=9)
    assert plan.feasible and {base_name(i["name"]) for i in shown(plan)} <= {
        "Chilli Paneer", "Paneer Tikka Salad", "Paneer Butter Masala", "Kadai Paneer"}
    # The same request without the words that carry its meaning is what used to be optimised.
    assert min(i["price_inr"] for i in shown(optimize(blr, VEG, Craving(max_total=300)))) < min(i["price_inr"] for i in shown(plan))


def test_the_four_best_are_typical_when_typical_dishes_fit(blr):
    plan = optimize(blr, VEG, Craving(occasion="dinner"))
    assert plan.typical < plan.valid and all(grade(i["name"], "dinner") == 2 for u in plan.universes for i in u["items"])
    cheapest = min(o.dish.price_inr for o in blr if not check_dish(o.dish, VEG) and grade(o.dish.name, "dinner") == 2)
    assert next(u for u in plan.universes if "VALUE" in u["universes"])["total_inr"] == cheapest


def test_a_named_dish_is_a_decision(blr):
    assert optimize(blr, VEG, Craving("pani puri", occasion="dinner")).feasible
    assert optimize(blr, VEG, Craving(cuisine="Desserts", occasion="dinner")).feasible


def test_relevance_takes_its_share_only_when_asked_for(blr):
    plain = optimize(blr, VEG, Craving()).recommendations[0]["score_breakdown"]
    asked = optimize(blr, VEG, Craving(goals=("light",))).recommendations[0]["score_breakdown"]
    assert set(plain) == set(WEIGHTS) and set(asked) == {"relevance", *WEIGHTS} and asked["relevance"] <= RELEVANCE


def test_relaxing_a_wish_is_offered_and_has_a_floor(blr):
    no_dairy = type(VEG)(VEG.diets, frozenset({"dairy", "peanut"}))
    plan = optimize(blr, no_dairy, Craving(occasion="dinner", goals=("high_protein",)))
    assert not plan.feasible and not plan.universes
    offer = next(n for n in plan.negotiation if n["relaxes"] == ["suitability"])
    assert "moderate protein" in offer["label"] and level(offer["example"]["items"][0]["name"], "high_protein") == FLOOR["high_protein"]
    assert not any("occasion" in n["relaxes"] for n in plan.negotiation)


def test_a_dessert_stays_sweet_and_only_without_a_dessert_kitchen_becomes_a_snack(blr):
    kept = optimize(blr, VEG, Craving(cuisine="Desserts", max_total=20))
    assert not kept.feasible and all("cuisine" not in n["relaxes"] for n in kept.negotiation)
    plan = optimize([o for o in blr if o.dish.restaurant.cuisine != "Desserts"], VEG, Craving(cuisine="Desserts", max_total=200))
    assert not plan.feasible and plan.negotiation
    assert all(grade(i["name"], "snack") == 2 for n in plan.negotiation for i in n["example"]["items"])


# ---- more matches ---------------------------------------------------------------------------

def test_pages_never_repeat_and_together_hold_every_match(blr):
    c = Craving(occasion="dinner", goals=("filling",), max_total=400)
    for sort in SORTS:
        pages, at = [], 0
        while (page := browse(blr, VEG, c, None, sort, at, 9))["items"]:
            pages += page["items"]
            at += 9
        assert len(pages) == page["total"] == len({(base_name(i["name"]), i["restaurant_id"]) for i in pages})
        fits = {(base_name(o.dish.name), o.dish.restaurant_id) for o in blr if not check_dish(o.dish, VEG) and o.dish.price_inr <= 400
                and level(o.dish.name, "filling") >= 2 and grade(o.dish.name, "dinner")}
        assert {(base_name(i["name"]), i["restaurant_id"]) for i in pages} == fits
        key = {"price": lambda i: i["price_inr"], "rating": lambda i: -i["rating"], "time": lambda i: i["eta_minutes"]}.get(sort)
        assert not key or [key(i) for i in pages] == sorted(map(key, pages))


def test_the_first_page_is_varied(blr):
    first = browse(blr, ANY, Craving(occasion="dinner"))["items"]
    assert len(first) == 9 and len({base_name(i["name"]) for i in first}) >= 6 and len({i["cuisine"] for i in first}) >= 3
    assert Counter(i["restaurant_id"] for i in first).most_common(1)[0][1] <= 2


def test_hidden_dishes_stay_hidden_in_every_size(blr):
    c = Craving("dosa")
    seen = [i["dish_id"] for i in browse(blr, VEG, c)["items"][:3]]
    places = {(base_name(o.dish.name), o.dish.restaurant_id) for o in blr if o.dish.id in seen}
    rest = browse(blr, VEG, Craving("dosa", exclude_dish_ids=tuple(seen)), limit=12)["items"]
    assert rest and not places & {(base_name(i["name"]), i["restaurant_id"]) for i in rest}


def post(s, **body):
    return httpx.post(f"{s.base}/api/matches", json=body, headers={"Authorization": f"Bearer {s.token}"})


def test_the_matches_endpoint_keeps_the_rules_of_the_order(shopper):
    s = shopper("veg", ["peanut"], budget=500)
    chat = Chat(s.base, s.token)
    chat("high protein dinner under 300, no soy")
    grid = next(c for c in chat.of("component") if c["name"] == "MoreMatches")["props"]
    loose = {**grid["search"], "max_total": 5000, "limit": 12}        # a client that asks for more than the order allows
    for sort in SORTS:
        for i in post(s, **loose, sort=sort).json()["items"]:
            d = DISHES[i["dish_id"]]
            assert d["veg_type"] == "veg" and d["price"] <= 300 and not {"peanut", "soy"} & set(d["allergens"])
            assert RESTAURANTS[d["restaurant_id"]]["is_open"] and level(d["name"], "high_protein") == 3
    assert "description" not in post(s, **loose).text
    for bad in ({"sort": "random"}, {"goals": ["magic"]}, {"limit": 500}, {"offset": -1}, {"exclude_dish_ids": ["D1"] * 101}):
        assert post(s, **bad).status_code == 422, bad
    assert httpx.post(f"{s.base}/api/matches", json={}).status_code == 401


def test_the_grid_is_only_an_offer(shopper):
    s = shopper("nonveg", budget=600)
    chat = Chat(s.base, s.token)
    chat("something filling for dinner")
    cart = chat.of("state")[-1]["cart"]
    grid = next(c for c in chat.of("component") if c["name"] == "MoreMatches")["props"]
    best = {i["dish_id"] for c in chat.of("component") if c["name"] == "FoodUniverse" for u in c["props"]["universes"] for i in u["items"]}
    ids = {i["dish_id"] for i in grid["matches"]["items"]}
    assert 6 <= len(ids) <= 12 and not ids & best and not ids & {i["dish_id"] for i in cart["items"]}
    post(s, **grid["search"], offset=9)
    after = httpx.get(f"{s.base}/api/cart", headers={"Authorization": f"Bearer {s.token}"}).json()
    assert (after["version"], after["items"]) == (cart["version"], cart["items"])
    assert httpx.get(f"{s.base}/api/orders", headers={"Authorization": f"Bearer {s.token}"}).json() == []


def test_show_me_more_keeps_every_constraint_and_changes_nothing(shopper):
    s = shopper("veg", ["peanut"], city="Delhi", budget=500)
    chat = Chat(s.base, s.token)
    chat("filling lunch under 350, not chinese")
    cart, seen = chat.of("state")[-1]["cart"], set()
    for ask in ("show me more options", "aur dikhao"):
        said = chat(ask)
        grids = [c["props"] for c in chat.of("component") if c["name"] == "MoreMatches"]
        assert grids and "under ₹350" in said and "no peanut" in said
        items = grids[0]["matches"]["items"]
        assert not seen & {i["dish_id"] for i in items}
        seen |= {i["dish_id"] for i in items}
        for i in items:
            assert i["price_inr"] <= 350 and i["cuisine"] not in ("Chinese", "Desserts") and level(i["name"], "filling") >= 2
        state = chat.of("state")[-1]
        assert state["cart"]["version"] == cart["version"] and state["pending"] == "approval"
        assert state["craving"]["goals"] == ["filling"] and state["craving"]["occasion"] == "lunch"


def test_more_brings_dishes_the_page_has_not_shown(shopper):
    s = shopper("nonveg", city="Mumbai")
    chat = Chat(s.base, s.token)
    chat("something filling")
    grid = next(c for c in chat.of("component") if c["name"] == "MoreMatches")["props"]
    paged = [i["dish_id"] for i in post(s, **grid["search"], offset=9).json()["items"]]
    r = httpx.post(f"{s.base}/api/chat", json={"message": "more options please", "conversation_id": chat.conv, "seen": paged},
                   headers={"Authorization": f"Bearer {s.token}"}, timeout=60)
    assert "MoreMatches" in r.text and not any(f'"dish_id": "{i}"' in r.text or f'"dish_id":"{i}"' in r.text.replace(
        '"exclude_dish_ids"', "") for i in paged)


def test_when_everything_was_shown_it_says_so(shopper):
    s = shopper("veg", city="Chennai", budget=500)
    chat = Chat(s.base, s.token)
    chat("rava upma under 260")
    for _ in range(4):
        said = chat("show me more options")
        if "everything that fits" in said:
            break
    assert "everything that fits" in said and not any(c["name"] == "MoreMatches" for c in chat.of("component"))


def test_an_answer_to_which_kind_of_dinner_is_still_dinner(shopper):
    s = shopper("veg", city="Delhi", budget=500)
    chat = Chat(s.base, s.token)
    assert "?" in chat("what should I have for dinner?") and not chat.of("state")[-1]["cart"]["items"]
    chat("something light")
    items = chat.of("state")[-1]["cart"]["items"]
    assert items and all(grade(i["name"], "dinner") and level(i["name"], "light") >= 2 for i in items)


def test_desserts_have_to_be_asked_for(shopper):
    s = shopper("veg", city="Pune")
    chat = Chat(s.base, s.token)
    chat("something under 150")
    assert not any(i["cuisine"] == "Desserts" for c in chat.of("component") if c["name"] == "MoreMatches"
                   for i in c["props"]["matches"]["items"]) and chat.of("state")[-1]["cart"]["items"][0]["cuisine"] != "Desserts"
    chat("actually something sweet")
    assert chat.of("state")[-1]["cart"]["items"][0]["cuisine"] == "Desserts"


def test_not_the_vada_is_about_the_cart_not_about_taste():
    assert (parse("not the vada").intent, parse("not the vada").target, parse("not the vada").exclude_words) == ("remove", "vada", [])
    assert parse("dinner but no rice").exclude_words == ["rice", "biryani"]


@pytest.mark.parametrize("said", ["no vada", "without the vada", "No vada, please."])
def test_no_vada_takes_the_vada_out_of_the_cart(shopper, said):
    s = shopper("veg")
    chat = Chat(s.base, s.token)
    chat("masala dosa and medu vada")
    assert len(chat.of("state")[-1]["cart"]["items"]) == 2
    chat(said)
    items = chat.of("state")[-1]["cart"]["items"]
    assert [base_name(i["name"]) for i in items] == ["Masala Dosa"]
