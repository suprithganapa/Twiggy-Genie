"""SmartMeal: deterministic selection of dishes. The language model never picks food.

One dish:   filter, then sort on an explicit score.                      O(n log n)
Many dishes: one CP-SAT model across all restaurants, solved per objective, proven optimal or time-limited.
Asked for a kind of meal ("a light lunch"): only dishes that suit it are candidates at all, so a dish can never win on
price, speed or rating alone. See suitability.py.
Nothing feasible: `negotiate` finds the smallest change to a *relaxable* limit that makes a real dish fit.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from ortools.sat.python import cp_model

from . import suitability
from .allergens import conflicts
from .catalog import Offer, base_name, dish_view, matches, words
from .shield import Restrictions, check_dish

WEIGHTS = {"dish_rating": 0.30, "value": 0.20, "speed": 0.18, "restaurant_rating": 0.12, "spice_fit": 0.12,
           "history": 0.08}
RELEVANCE = 0.40       # share of the score taken by suitability when a kind of meal was asked for; the rest shrinks to 0.60
SOLVER_SECONDS = 1.0
SORTS = ("relevance", "price", "rating", "time")


@dataclass(frozen=True)
class Craving:
    query: str | None = None
    cuisine: str | None = None
    restaurant_id: str | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    max_total: int | None = None
    max_eta_minutes: int | None = None
    min_rating: float | None = None
    portions: int = 1      # of each dish
    dish_count: int = 1    # distinct dishes in the meal
    exclude_dish_ids: tuple[str, ...] = ()
    exclude_words: tuple[str, ...] = ()
    wanted: tuple[tuple[str, int], ...] = ()  # several named dishes: (words, quantity)
    occasion: str | None = None               # see suitability.py
    goals: tuple[str, ...] = ()
    goal_level: int | None = None             # a lower bar for `goals`, only after the user accepted it
    exclude_cuisines: tuple[str, ...] = ()

    @property
    def is_combo(self) -> bool:
        return self.dish_count > 1 or bool(self.wanted)

    @property
    def sitting(self) -> str | None:
        """The occasion, when it should narrow the choice. "Pani puri for dinner" is a decision, not a mistake."""
        return None if self.query or self.wanted or self.cuisine == "Desserts" else self.occasion

    @property
    def wishes(self) -> tuple[str, ...]:
        return () if self.wanted else self.goals


@dataclass(frozen=True)
class Taste:
    """Soft preferences learned from history. They re-order valid dishes and can never admit an invalid one."""
    cuisines: tuple[str, ...] = ()
    dishes: tuple[str, ...] = ()
    restaurants: tuple[str, ...] = ()
    spice: float | None = None


# Relaxable limits: name -> predicate. Diet and allergens are intentionally not here.
def _limits(c: Craving) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if c.wanted:
        out["dish"] = lambda o: any(matches(q, o.dish.name) for q, _ in c.wanted)
    elif c.query:
        out["dish"] = lambda o: matches(c.query, o.dish.name)
    if c.cuisine:
        out["cuisine"] = lambda o: o.dish.restaurant.cuisine == c.cuisine
    if c.restaurant_id:
        out["restaurant"] = lambda o: o.dish.restaurant_id == c.restaurant_id
    if c.min_spice is not None or c.max_spice is not None:
        out["spice"] = lambda o: (c.min_spice or 0) <= o.dish.spice_level <= (5 if c.max_spice is None else c.max_spice)
    if c.max_total is not None:
        out["budget"] = lambda o: o.dish.price_inr * c.portions <= c.max_total
    if c.max_eta_minutes is not None:
        out["delivery time"] = lambda o: o.eta <= c.max_eta_minutes
    if c.min_rating is not None:
        out["rating"] = lambda o: o.dish.rating >= c.min_rating
    if c.wishes:
        need = {g: max(suitability.FLOOR[g], min(suitability.NEED[g], c.goal_level or 3)) for g in c.wishes}
        out["suitability"] = lambda o: all(suitability.level(o.dish.name, g) >= n for g, n in need.items())
    if c.sitting:
        out["occasion"] = lambda o: suitability.grade(o.dish.name, c.sitting or "") > 0
    return out


@dataclass
class Meal:
    offers: list[Offer]
    quantities: list[int]
    score: float
    breakdown: dict[str, float]
    proven_optimal: bool = True

    @property
    def total(self) -> int:
        return sum(o.dish.price_inr * q for o, q in zip(self.offers, self.quantities, strict=True))

    @property
    def eta(self) -> int:
        return max(o.eta for o in self.offers)

    @property
    def rating(self) -> float:
        return round(sum(o.dish.rating for o in self.offers) / len(self.offers), 2)

    @property
    def key(self) -> tuple[str, ...]:
        return tuple(sorted(o.dish.id for o in self.offers))

    def view(self) -> dict[str, Any]:
        rest = self.offers[0].dish.restaurant
        return {"items": [dish_view(o.dish, None, o.eta) | {"quantity": q}
                          for o, q in zip(self.offers, self.quantities, strict=True)],
                "restaurant_id": rest.id, "restaurant_name": rest.name, "cuisine": rest.cuisine,
                "total_inr": self.total, "eta_minutes": self.eta, "rating": self.rating, "score": round(self.score, 3),
                "score_breakdown": {k: round(v, 3) for k, v in self.breakdown.items()}}


class Scorer:
    """Normalises within the feasible set, so a score reads as 'how good among what you can actually have'."""

    def __init__(self, pool: list[Offer], craving: Craving, taste: Taste):
        self.c, self.t = craving, taste
        prices, etas = [o.dish.price_inr for o in pool], [o.eta for o in pool]
        self.p0, self.p1, self.e0, self.e1 = min(prices), max(prices), min(etas), max(etas)
        self.asked = bool(craving.sitting or craving.wishes)
        self.weights = {"relevance": RELEVANCE} | {k: w * (1 - RELEVANCE) for k, w in WEIGHTS.items()} if self.asked else WEIGHTS

    def parts(self, o: Offer) -> dict[str, float]:
        d, rest = o.dish, o.dish.restaurant
        if self.c.min_spice is not None or self.c.max_spice is not None:
            # Asked for spicy: hotter is better. Asked for mild: milder is better.
            spice = d.spice_level / 5 if self.c.min_spice else 1 - d.spice_level / 5
        else:
            spice = 1 - abs(d.spice_level - self.t.spice) / 5 if self.t.spice is not None else 0.5
        history = 0.5 * (base_name(d.name) in self.t.dishes) + 0.3 * (rest.cuisine in self.t.cuisines) \
            + 0.2 * (rest.id in self.t.restaurants)
        relevance = {"relevance": suitability.fit(d.name, self.c.sitting, self.c.wishes)} if self.asked else {}
        return relevance | {"dish_rating": (d.rating - 3) / 2, "restaurant_rating": (rest.rating - 3) / 2,
                "value": 1 - (d.price_inr - self.p0) / max(1, self.p1 - self.p0),
                "speed": 1 - (o.eta - self.e0) / max(1, self.e1 - self.e0), "spice_fit": spice, "history": history}

    def score(self, o: Offer) -> float:
        return sum(self.weights[k] * v for k, v in self.parts(o).items())

    def meal(self, offers: list[Offer], quantities: list[int], optimal: bool = True) -> Meal:
        parts = [self.parts(o) for o in offers]
        mean = {k: w * sum(p[k] for p in parts) / len(parts) for k, w in self.weights.items()}
        return Meal(offers, quantities, sum(mean.values()), mean, optimal)


UNIVERSES = {
    "VELOCITY": "Fastest valid delivery", "VALUE": "Lowest valid total",
    "INDULGENCE": "Highest-rated valid meal", "EQUILIBRIUM": "Best overall balance"}


def _single(pool: list[Offer], s: Scorer, objective: str, portions: int) -> Meal:
    keys = {"VELOCITY": lambda o: (o.eta, -s.score(o), o.dish.id),
            "VALUE": lambda o: (o.dish.price_inr, -s.score(o), o.dish.id),
            "INDULGENCE": lambda o: (-o.dish.rating, -s.score(o), o.dish.id),
            "EQUILIBRIUM": lambda o: (-s.score(o), o.dish.id)}
    return s.meal([min(pool, key=keys[objective])], [portions])


def _combo(pool: list[Offer], s: Scorer, objective: str, c: Craving) -> Meal | None:
    """Slots are either one group of `dish_count` different dishes, or one slot per named dish."""
    slots = [(q, n, 1) for q, n in c.wanted] or [(None, c.portions, c.dish_count)]
    m = cp_model.CpModel()
    picks = [(i, o, qty, m.new_bool_var(f"{i}:{o.dish.id}")) for i, (q, qty, _) in enumerate(slots)
             for o in pool if q is None or matches(q, o.dish.name)]
    at = {r: m.new_bool_var(r) for r in sorted({o.dish.restaurant_id for o in pool})}
    m.add_exactly_one(at.values())                                     # one restaurant
    for i, (_, _, count) in enumerate(slots):                          # required dishes
        m.add(sum(v for j, _, _, v in picks if j == i) == count)
    names: dict[str, list[Any]] = {}
    for _, o, _, v in picks:
        m.add_implication(v, at[o.dish.restaurant_id])
        names.setdefault(base_name(o.dish.name), []).append(v)
    for group in names.values():                                       # variety: no two sizes of the same dish
        m.add_at_most_one(group)
    cost = sum(v * o.dish.price_inr * qty for _, o, qty, v in picks)
    if c.max_total is not None:
        m.add(cost <= c.max_total)
    eta = m.new_int_var(0, max(o.eta for o in pool), "eta")
    for _, o, _, v in picks:
        m.add(eta >= o.eta).only_enforce_if(v)
    score = sum(v * round(1000 * s.score(o)) for _, o, _, v in picks)
    rating = sum(v * round(10 * o.dish.rating) for _, o, _, v in picks)
    big = 1000 * sum(n for _, _, n in slots) + 1                       # primary objective first, score breaks ties
    m.minimize({"VELOCITY": eta * big - score, "VALUE": cost * big - score, "INDULGENCE": -rating * big - score,
                "EQUILIBRIUM": -score}[objective])
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = SOLVER_SECONDS
    solver.parameters.num_workers = 1                                  # deterministic
    solver.parameters.random_seed = 7
    status = solver.solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    chosen = [(o, qty) for _, o, qty, v in picks if solver.value(v)]
    return s.meal([o for o, _ in chosen], [q for _, q in chosen], status == cp_model.OPTIMAL)


def solve(pool: list[Offer], c: Craving, taste: Taste) -> dict[str, Meal]:
    if not pool:
        return {}
    s = Scorer(pool, c, taste)
    if not c.is_combo:
        return {u: _single(pool, s, u, c.portions) for u in UNIVERSES}
    found = {u: _combo(pool, s, u, c) for u in UNIVERSES}
    return {} if any(m is None for m in found.values()) else found  # type: ignore[return-value]


def pareto(pool: list[Offer]) -> set[str]:
    """Dishes no other dish beats on price, time and rating at once. Sweep in price order, O(n * front)."""
    front: list[Offer] = []
    for o in sorted(pool, key=lambda o: (o.dish.price_inr, o.eta, -o.dish.rating, o.dish.id)):
        if not any(f.eta <= o.eta and f.dish.rating >= o.dish.rating for f in front):
            front.append(o)
    return {o.dish.id for o in front}


def _universes(meals: dict[str, Meal]) -> list[dict[str, Any]]:
    """Identical solutions are merged and carry several labels; differences are never invented."""
    merged: dict[tuple[str, ...], dict[str, Any]] = {}
    for name in ("EQUILIBRIUM", "VELOCITY", "VALUE", "INDULGENCE"):
        m = meals[name]
        entry = merged.setdefault(m.key, m.view() | {"universes": [], "proven_optimal": m.proven_optimal})
        entry["universes"].append(name)
    base = meals["EQUILIBRIUM"]
    dearest = max(e["total_inr"] for e in merged.values())
    for e in merged.values():
        e["versus_equilibrium"] = {"price_inr": e["total_inr"] - base.total, "eta_minutes": e["eta_minutes"] - base.eta,
                                   "rating": round(e["rating"] - base.rating, 2)}
        e["saves_inr"] = dearest - e["total_inr"]
    return list(merged.values())


@dataclass
class Plan:
    feasible: bool
    universes: list[dict[str, Any]] = field(default_factory=list)
    recommendations: list[dict[str, Any]] = field(default_factory=list)
    considered: int = 0
    valid: int = 0
    typical: int = 0          # of those, how many the four best were chosen from (see `_core`)
    rejected: dict[str, int] = field(default_factory=dict)
    subject_total: int = 0    # dishes matching what was asked for (dish, cuisine, restaurant), before any other rule
    subject_blocked: int = 0  # of those, how many this eater's diet or allergens rule out
    subject_reasons: dict[str, int] = field(default_factory=dict)  # which rule blocks how many of them
    blocked_examples: list[str] = field(default_factory=list)
    negotiation: list[dict[str, Any]] = field(default_factory=list)
    more: dict[str, Any] = field(default_factory=lambda: {"items": [], "total": 0})

    def view(self) -> dict[str, Any]:
        return asdict(self)


def _distinct(pool: Iterable[Offer], s: Scorer, n: int) -> list[Offer]:
    """Top scores, but not eight sizes of the same dish."""
    out: list[Offer] = []
    seen: Counter[str] = Counter()
    for o in sorted(pool, key=lambda o: (-s.score(o), o.dish.id)):
        name = base_name(o.dish.name)
        if seen[name] < 2 and (name, o.dish.restaurant_id) not in {(base_name(p.dish.name), p.dish.restaurant_id)
                                                                   for p in out}:
            out.append(o)
            seen[name] += 1
        if len(out) == n:
            break
    return out


def _core(pool: list[Offer], c: Craving) -> list[Offer]:
    """The four best come from dishes that are typical for the occasion, when there are any: plain rice may count as a
    dinner, but it should not be the "cheapest dinner" while real ones fit."""
    if not c.sitting:
        return pool
    return [o for o in pool if suitability.grade(o.dish.name, c.sitting) == 2] or pool


def _passes(o: Offer, r: Restrictions, c: Craving) -> bool:
    """Not named by the user as unwanted. Diet and allergens are checked separately."""
    return o.dish.id not in c.exclude_dish_ids and o.dish.restaurant.cuisine not in c.exclude_cuisines \
        and not any(matches(w, o.dish.name) for w in c.exclude_words)


def _place(o: Offer) -> tuple[str, str]:
    return base_name(o.dish.name), o.dish.restaurant_id


def _page(pool: list[Offer], s: Scorer, sort: str, offset: int, limit: int, hidden: set[tuple[str, str]],
          shown: list[Offer]) -> dict[str, Any]:
    """Single dishes that fit, one entry per dish and kitchen. By relevance the list is also varied: each repeat of a
    dish, kitchen or cuisine costs a little score, so 27 matches are not 27 dosas. O(n log n + n * (offset + limit))."""
    order = {"price": lambda o: (o.dish.price_inr, -s.score(o), o.dish.id), "rating": lambda o: (-o.dish.rating, -s.score(o), o.dish.id),
             "time": lambda o: (o.eta, -s.score(o), o.dish.id)}.get(sort, lambda o: (-s.score(o), o.dish.id))
    best: dict[tuple[str, str], Offer] = {}
    for o in sorted(pool, key=order):
        if _place(o) not in hidden:
            best.setdefault(_place(o), o)
    left = list(best.values())
    total = len(left)
    if sort == "relevance":
        scored = [(s.score(o), o) for o in left]
        seen: Counter[str] = Counter(k for o in shown for k in (*_place(o), o.dish.restaurant.cuisine))
        ranked: list[Offer] = []
        while scored and len(ranked) < offset + limit:
            at = max(range(len(scored)), key=lambda i: scored[i][0] - 0.10 * seen[base_name(scored[i][1].dish.name)]
                     - 0.05 * seen[scored[i][1].dish.restaurant_id] - 0.02 * seen[scored[i][1].dish.restaurant.cuisine])
            o = scored.pop(at)[1]
            seen.update((*_place(o), o.dish.restaurant.cuisine))
            ranked.append(o)
        left = ranked
    keep = ("compatible", "blocked_reasons")
    return {"items": [{k: v for k, v in dish_view(o.dish, None, o.eta).items() if k not in keep} |
                      {"score": round(s.score(o), 3), "tag": suitability.tag(o.dish.name, s.c.wishes)}
                      for o in left[offset:offset + limit]], "total": total}


def browse(offers: list[Offer], r: Restrictions, c: Craving, taste: Taste | None = None, sort: str = "relevance",
           offset: int = 0, limit: int = 9) -> dict[str, Any]:
    """One page of every single dish that keeps to the same rules as a recommendation. `exclude_dish_ids` hides those
    dishes in every size."""
    hide = [o for o in offers if o.dish.id in c.exclude_dish_ids]
    limits = _limits(c).values()
    open_c = replace(c, exclude_dish_ids=())
    pool = [o for o in offers if not check_dish(o.dish, r) and _passes(o, r, open_c) and all(ok(o) for ok in limits)]
    if not pool:
        return {"items": [], "total": 0}
    return _page(pool, Scorer(pool, c, taste or Taste()), sort, offset, limit, {_place(o) for o in hide}, hide)


def optimize(offers: list[Offer], r: Restrictions, c: Craving, taste: Taste | None = None, top: int = 6,
             more: int = 0, more_only: bool = False) -> Plan:
    """`more` adds a page of further matches. With `more_only` nothing is recommended: every match belongs to that page,
    and `exclude_dish_ids` hides a dish in all its sizes."""
    taste = taste or Taste()
    limits = _limits(c)
    safe, rejected, blocked = [], Counter[str](), []
    subject = [limits[k] for k in ("dish", "cuisine", "restaurant") if k in limits]
    asked = asked_blocked = 0
    reasons: Counter[str] = Counter()
    for o in offers:
        bad = check_dish(o.dish, r)
        named = bool(subject) and all(ok(o) for ok in subject)
        asked += named
        asked_blocked += named and bool(bad)
        if bad:
            kinds = {v.code for v in bad}
            rejected.update("allergen" if k == "ALLERGEN_CONFLICT" else "diet" for k in kinds)
            if named:
                reasons.update(conflicts(r.allergens, o.dish.allergens, o.dish.name))
                reasons.update(["diet"] if "DIET_CONFLICT" in kinds else [])
            if named and len(blocked) < 3 and bad[0].message not in blocked:
                blocked.append(bad[0].message)
        elif _passes(o, r, c):
            safe.append(o)
    pool = []
    for o in safe:
        failed = [k for k, ok in limits.items() if not ok(o)]
        rejected.update(failed)
        if not failed:
            pool.append(o)
    if more_only:
        found = browse(offers, r, c, taste, limit=more or 9)
        if found["items"]:
            return Plan(True, considered=len(offers), valid=len(pool), typical=len(pool), rejected=dict(rejected), more=found)
        seen = {_place(o) for o in offers if o.dish.id in c.exclude_dish_ids}
        return Plan(False, considered=len(offers), rejected=dict(rejected),
                    negotiation=negotiate(offers, [o for o in safe if _place(o) not in seen], c, taste))
    core = _core(pool, c)
    meals = solve(core, c, taste)
    if not meals and len(core) < len(pool):
        core, meals = pool, solve(pool, c, taste)
    plan = Plan(bool(meals), considered=len(offers), valid=len(pool), typical=len(core), rejected=dict(rejected),
                subject_total=asked, subject_blocked=asked_blocked,
                subject_reasons=dict(reasons.most_common()), blocked_examples=blocked)
    if meals:
        s, front = Scorer(core, c, taste), pareto(core)
        plan.universes = _universes(meals)
        plan.recommendations = [s.meal([o], [c.portions]).view() | {"pareto": o.dish.id in front}
                                for o in _distinct(core, s, top)]
        if more:
            chosen = list({o.dish.id: o for m in meals.values() for o in m.offers}.values())
            plan.more = _page(pool, Scorer(pool, c, taste), "relevance", 0, more, {_place(o) for o in chosen}, chosen)
    else:
        plan.negotiation = negotiate(offers, safe, c, taste)
    return plan


# ---- counterfactuals ------------------------------------------------------------------------

def _drop(c: Craving, name: str) -> Craving:
    return replace(c, **{"dish": {"query": None, "wanted": ()}, "cuisine": {"cuisine": None}, "restaurant": {"restaurant_id": None},
                         "spice": {"min_spice": None, "max_spice": None}, "budget": {"max_total": None},
                         "delivery time": {"max_eta_minutes": None}, "rating": {"min_rating": None},
                         "suitability": {"goal_level": 1}}[name])


def _fit(c: Craving, name: str, meal: Meal) -> tuple[dict[str, Any], str]:
    """The tightest value of the dropped limit that this meal satisfies."""
    if name == "budget":
        return {"max_total": meal.total}, f"Raise the budget by ₹{meal.total - (c.max_total or 0)} to ₹{meal.total}"
    if name == "delivery time":
        return {"max_eta_minutes": meal.eta}, f"Allow {meal.eta - (c.max_eta_minutes or 0)} more minutes " \
                                              f"({meal.eta} in total)"
    levels = [o.dish.spice_level for o in meal.offers]
    if name == "spice":
        return {"min_spice": min(levels), "max_spice": max(levels)}, f"Accept spice level {levels[0]} of 5"
    if name == "rating":
        low = min(o.dish.rating for o in meal.offers)
        return {"min_rating": low}, f"Accept a {low} rating"
    if name == "cuisine":
        cuisine = meal.offers[0].dish.restaurant.cuisine
        return {"cuisine": cuisine}, f"Try {cuisine} instead"
    if name == "suitability":
        low = min(suitability.level(o.dish.name, g) for o in meal.offers for g in c.wishes)
        short = next(g for g in c.wishes if any(suitability.level(o.dish.name, g) < suitability.NEED[g] for o in meal.offers))
        return {"goal_level": low}, suitability.SOFTER[short]
    if name == "restaurant":
        return {"restaurant_id": None}, f"Order from {meal.offers[0].dish.restaurant.name} instead"
    dish = base_name(meal.offers[0].dish.name)
    return {"query": dish}, f"Have {dish} instead"


def negotiate(offers: list[Offer], safe: list[Offer], c: Craving, taste: Taste) -> list[dict[str, Any]]:
    """Relax one limit at a time (then pairs) and report the smallest change that works.

    `safe` already excludes every dish that breaks diet or allergens, so no suggestion can.
    """
    # A dinner is never answered with a snack. Something sweet stays sweet while any dessert kitchen can serve it; when none
    # can, the nearest thing is a snack, never lemon rice.
    sweet = c.cuisine == "Desserts"
    keep = {"occasion"} | ({"cuisine"} if sweet and any(o.dish.restaurant.cuisine == "Desserts" for o in safe) else set())
    names = [n for n in _limits(c) if n not in keep]
    if not names or not safe:
        return []
    objective = {"budget": "VALUE", "delivery time": "VELOCITY"}

    def candidates(dropped: tuple[str, ...]) -> list[dict[str, Any]]:
        loose = c
        for n in dropped:
            loose = _drop(loose, n)
        pool = [o for o in safe if all(ok(o) for ok in _limits(loose).values())]
        if sweet and "cuisine" in dropped:
            pool = [o for o in pool if suitability.grade(o.dish.name, "snack") == 2]
        if not pool:
            return []
        s, metric = Scorer(pool, loose, taste), dropped[0]
        if metric == "spice":
            lo, hi = c.min_spice or 0, 5 if c.max_spice is None else c.max_spice
            gap = min(max(lo - o.dish.spice_level, o.dish.spice_level - hi) for o in pool)
            pool = [o for o in pool if max(lo - o.dish.spice_level, o.dish.spice_level - hi) == gap]
        elif metric == "suitability":  # as close to the wish as anything gets
            most = max(suitability.fit(o.dish.name, None, c.wishes) for o in pool)
            pool = [o for o in pool if suitability.fit(o.dish.name, None, c.wishes) == most]
        elif metric == "dish":  # stay close to what was asked for: same cuisine, then shared words
            text = c.query or " ".join(q for q, _ in c.wanted)
            cuisines = {o.dish.restaurant.cuisine for o in offers if matches(text, o.dish.name)}
            terms = set(words(text))
            pool = [o for o in pool if o.dish.restaurant.cuisine in cuisines] or \
                [o for o in pool if terms & set(words(o.dish.name))] or pool
            most = max(len(terms & set(words(o.dish.name))) for o in pool)
            pool = [o for o in pool if len(terms & set(words(o.dish.name))) == most]
        meals: list[Meal] = []
        if metric in ("dish", "cuisine") and not loose.is_combo:
            seen: set[str] = set()
            for o in sorted(pool, key=lambda o: (-s.score(o), o.dish.id)):
                tag = base_name(o.dish.name) if metric == "dish" else o.dish.restaurant.cuisine
                if tag not in seen:
                    seen.add(tag)
                    meals.append(s.meal([o], [c.portions]))
                if len(meals) == 3:
                    break
        else:
            best = _single(pool, s, objective.get(metric, "EQUILIBRIUM"), c.portions) if not loose.is_combo else \
                _combo(pool, s, objective.get(metric, "EQUILIBRIUM"), loose)
            meals = [best] if best else []
        out = []
        for meal in meals:
            changes, labels = {}, []
            for n in dropped:
                change, label = _fit(c, n, meal)
                changes |= change
                labels.append(label)
            out.append({"relaxes": list(dropped), "label": " and ".join([labels[0], *(x[0].lower() + x[1:]
                        for x in labels[1:])]), "changes": changes, "example": meal.view()})
        return out

    single = [s for n in names for s in candidates((n,))]
    if single:
        return single[:5]
    pairs = [(a, b) for i, a in enumerate(names) for b in names[i + 1:]]
    double = [s for p in pairs for s in candidates(p)[:1]]
    if double:
        return double[:4]
    return candidates(tuple(names))[:1]
