"""The optimizer against brute force, on real dishes, with no server involved."""

from itertools import combinations
from types import SimpleNamespace

import pytest
from conftest import DISHES, RESTAURANTS

from app.accounts import UserContext
from app.catalog import Offer, base_name
from app.optimizer import Craving, optimize, pareto
from app.shield import Restrictions, check_dish, diet_allows, travel_to


def offers(city):
    ctx = UserContext("u", "eval", "", "nonveg", frozenset(), None, city, *CENTRE[city], "", "city_centroid")
    out = []
    for d in DISHES.values():
        r = RESTAURANTS[d["restaurant_id"]]
        if r["city"] == city and r["is_open"]:
            dish = SimpleNamespace(**{k: v for k, v in d.items() if k not in ("price", "allergens")},
                                   price_inr=d["price"], allergens=frozenset(d["allergens"]),
                                   restaurant=SimpleNamespace(**r))
            out.append(Offer(dish, *travel_to(ctx, dish.restaurant)))
    return out


CENTRE = {c: (sum(r["lat"] for r in RESTAURANTS.values() if r["city"] == c) / 20,
              sum(r["lng"] for r in RESTAURANTS.values() if r["city"] == c) / 20) for c in ("Bengaluru", "Hyderabad")}
ANY = Restrictions(frozenset({"nonveg"}), frozenset())
VEG = Restrictions(frozenset({"veg"}), frozenset({"peanut"}))


@pytest.fixture(scope="module")
def blr():
    return offers("Bengaluru")


def test_single_dish_universes_are_the_true_extremes(blr):
    c = Craving(min_spice=3, max_total=300, max_eta_minutes=35)
    plan = optimize(blr, VEG, c)
    pool = [o for o in blr if not check_dish(o.dish, VEG) and o.dish.spice_level >= 3 and o.dish.price_inr <= 300
            and o.eta <= 35]
    by = {n: u for u in plan.universes for n in u["universes"]}
    assert plan.valid == len(pool) and set(by) == {"VELOCITY", "VALUE", "INDULGENCE", "EQUILIBRIUM"}
    assert by["VELOCITY"]["eta_minutes"] == min(o.eta for o in pool)
    assert by["VALUE"]["total_inr"] == min(o.dish.price_inr for o in pool)
    assert by["INDULGENCE"]["rating"] == max(o.dish.rating for o in pool)
    assert by["EQUILIBRIUM"]["score"] == max(m["score"] for m in plan.recommendations)


def test_combo_solver_matches_brute_force(blr):
    small = [o for o in blr if o.dish.restaurant_id in ("R001", "R085") and not check_dish(o.dish, VEG)]
    plan = optimize(small, VEG, Craving(dish_count=3, max_total=900))
    valid = [m for m in combinations(small, 3) if len({o.dish.restaurant_id for o in m}) == 1
             and len({base_name(o.dish.name) for o in m}) == 3 and sum(o.dish.price_inr for o in m) <= 900]
    by = {n: u for u in plan.universes for n in u["universes"]}
    assert by["VALUE"]["total_inr"] == min(sum(o.dish.price_inr for o in m) for m in valid)
    assert by["VELOCITY"]["eta_minutes"] == min(max(o.eta for o in m) for m in valid)
    for u in plan.universes:
        assert len({i["restaurant_id"] for i in u["items"]}) == 1 and u["total_inr"] <= 900 and u["proven_optimal"]


def test_named_dishes_get_their_own_quantities(blr):
    plan = optimize(blr, ANY, Craving(wanted=(("masala dosa", 2), ("lemon rice", 1))))
    for u in plan.universes:
        got = {base_name(i["name"]): i["quantity"] for i in u["items"]}
        assert got.get("Lemon Rice") == 1 and sum(got.values()) == 3


def test_identical_universes_are_merged(blr):
    only = [next(o for o in blr if o.dish.id == "D0001")]
    plan = optimize(only, ANY, Craving())
    assert len(plan.universes) == 1 and len(plan.universes[0]["universes"]) == 4


def test_negotiation_is_minimal_and_actually_works(blr):
    c = Craving(query="masala dosa", max_total=100)
    plan = optimize(blr, VEG, c)
    budget = next(n for n in plan.negotiation if n["relaxes"] == ["budget"])
    cheapest = min(o.dish.price_inr for o in blr if {"masala", "dosa"} <= set(o.dish.name.lower().split()))
    assert not plan.feasible and budget["changes"]["max_total"] == cheapest
    assert optimize(blr, VEG, Craving(query="masala dosa", max_total=cheapest)).feasible
    assert not optimize(blr, VEG, Craving(query="masala dosa", max_total=cheapest - 1)).feasible


@pytest.mark.parametrize("allergen", ["soy", "gluten", "dairy", "peanut", "tree_nut", "egg", "shellfish"])
@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_no_output_ever_breaks_diet_or_allergens(diet, allergen):
    r = Restrictions(frozenset({diet}), frozenset({allergen}))
    for city in ("Bengaluru", "Hyderabad"):
        pool = offers(city)
        for c in (Craving(), Craving(cuisine="Chinese"), Craving(query="prawn curry", max_total=200),
                  Craving(cuisine="Desserts", max_total=120, max_eta_minutes=20)):
            plan = optimize(pool, r, c)
            for meal in [*plan.universes, *plan.recommendations, *(n["example"] for n in plan.negotiation)]:
                for i in meal["items"]:
                    raw = DISHES[i["dish_id"]]
                    assert allergen not in raw["allergens"]
                    assert diet_allows(diet, raw["veg_type"], raw["jain_friendly"])
            for n in plan.negotiation:
                assert not {"diet", "allergens", "exclude_allergens"} & set(n["changes"])


def test_pareto_front_is_undominated(blr):
    front = pareto(blr)
    for o in (x for x in blr if x.dish.id in front):
        assert not any(p.dish.price_inr <= o.dish.price_inr and p.eta <= o.eta and p.dish.rating >= o.dish.rating
                       and (p.dish.price_inr, p.eta, p.dish.rating) != (o.dish.price_inr, o.eta, o.dish.rating)
                       for p in blr)
