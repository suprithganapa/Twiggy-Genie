"""Genie Shield: the deterministic policy engine.

Every path that can change a cart or create an order (REST, MCP, agent, group) goes through this module.
It never consults a language model and never reads restaurant descriptions.
"""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from .accounts import UserContext
from .allergens import canonical_set, conflicts, unverifiable
from .config import settings
from .geo import haversine_km, travel_minutes, within_hours
from .models import Dish, Restaurant, now

DIET_LABEL = {"veg": "vegetarian", "jain": "Jain", "eggetarian": "eggetarian", "nonveg": "non-vegetarian"}
DISCLAIMER = ("Checked against the allergens listed in the menu data only. Kitchens may share equipment, so "
              "cross-contamination cannot be ruled out. If your allergy is severe, contact the restaurant.")


def diet_allows(diet: str, veg_type: str, jain_friendly: bool) -> bool:
    match diet:
        case "jain":
            return veg_type == "veg" and jain_friendly
        case "veg":
            return veg_type == "veg"
        case "eggetarian":
            return veg_type in ("veg", "egg")
        case "nonveg":
            return True
    return False  # an unknown diet fails closed


@dataclass(frozen=True)
class Restrictions:
    """What one eater may be served. `diets` must all allow the dish, so adding one can only tighten."""
    diets: frozenset[str]
    allergens: frozenset[str]
    whose: str = "your"
    this_order: frozenset[str] = frozenset()   # of `allergens`, those excluded for one order. Wording only.

    def tightened(self, limits: dict[str, Any]) -> "Restrictions":
        extra = {limits["diet"]} if limits.get("diet") else set()
        asked = canonical_set(limits.get("exclude_allergens"))
        return Restrictions(self.diets | extra, self.allergens | asked, self.whose, frozenset(asked - self.allergens))


def restrictions_of(ctx: UserContext, limits: dict[str, Any] | None = None) -> Restrictions:
    return Restrictions(frozenset({ctx.diet}), ctx.allergens).tightened(limits or {})


@dataclass(frozen=True)
class Violation:
    code: str
    message: str
    dish_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "dish_id": self.dish_id}


def check_dish(dish: Dish, r: Restrictions) -> list[Violation]:
    out = []
    for diet in sorted(r.diets):
        if not diet_allows(diet, dish.veg_type, dish.jain_friendly):
            why = "is not marked Jain-friendly" if diet == "jain" and dish.veg_type == "veg" else \
                f"is {'an egg' if dish.veg_type == 'egg' else 'a non-vegetarian'} dish"
            out.append(Violation("DIET_CONFLICT", f"{dish.name} {why}, which conflicts with {r.whose} "
                                                  f"{DIET_LABEL[diet]} diet.", dish.id))
    hit = conflicts(r.allergens, dish.allergens, dish.name)
    if hit:
        names = ", ".join(a.replace("_", " ") for a in hit)
        why = "you asked to leave out of this order" if set(hit) <= r.this_order else f"is on {r.whose} allergen list"
        out.append(Violation("ALLERGEN_CONFLICT", f"{dish.name} contains {names}, which {why}.", dish.id))
    return out


def check_restaurant(rest: Restaurant, city: str) -> list[Violation]:
    out = []
    if not rest.is_open:
        out.append(Violation("RESTAURANT_CLOSED", f"{rest.name} is closed and is not taking orders."))
    elif settings.open_hours_mode == "strict" and not within_hours(rest.open_hours):
        out.append(Violation("RESTAURANT_CLOSED", f"{rest.name} only takes orders {rest.open_hours} IST."))
    if rest.city != city:
        out.append(Violation("CITY_NOT_SERVICEABLE", f"{rest.name} is in {rest.city}; your address is in {city}."))
    return out


def travel_to(ctx: UserContext, rest: Restaurant) -> tuple[float, int]:
    km = haversine_km(rest.lat, rest.lng, ctx.lat, ctx.lng)
    return round(km, 2), travel_minutes(km)


@dataclass
class Line:
    dish: Dish
    quantity: int
    eaters: list[Restrictions]  # everyone who will eat it; group orders have several


@dataclass
class Assessment:
    total_inr: int
    prep_minutes: int
    travel_minutes: int
    distance_km: float
    violations: list[Violation]
    extra_approval: list[dict[str, str]]
    warnings: list[str]
    checks: list[dict[str, Any]] = field(default_factory=list)

    @property
    def eta_minutes(self) -> int:
        return self.prep_minutes + self.travel_minutes


def assess(ctx: UserContext, lines: list[Line], limits: dict[str, Any], budget_inr: int | None) -> Assessment:
    """Evaluate a whole cart. Called when it is viewed, previewed and, again, at the moment of placement."""
    total = sum(ln.dish.price_inr * ln.quantity for ln in lines)
    prep = max((ln.dish.prep_minutes for ln in lines), default=0)
    rest = lines[0].dish.restaurant if lines else None
    km, travel = travel_to(ctx, rest) if rest else (0.0, 0)
    violations: list[Violation] = []
    checks: list[dict[str, Any]] = []
    warnings: list[str] = []

    def record(check: str, label: str, found: Iterable[Violation], ok: str, status: str = "pass") -> None:
        found = list(found)
        violations.extend(found)
        checks.append({"check": check, "label": label, "status": "fail" if found else status,
                       "code": found[0].code if found else "OK" if status == "pass" else status.upper(),
                       "detail": " ".join(v.message for v in found) or ok})

    record("ownership", "Ownership", [], "Cart belongs to the signed-in user.")
    per_dish = [v for ln in lines for eater in ln.eaters for v in check_dish(ln.dish, eater)]
    diets = sorted({d for ln in lines for e in ln.eaters for d in e.diets})
    record("diet", "Diet", [v for v in per_dish if v.code == "DIET_CONFLICT"],
           f"Every dish fits: {', '.join(DIET_LABEL[d] for d in diets) or 'no items'}.")
    allergens = frozenset(a for ln in lines for e in ln.eaters for a in e.allergens)
    unknown = unverifiable(allergens)
    verified = sorted(allergens - set(unknown))
    text = f"No listed {', '.join(a.replace('_', ' ') for a in verified)}." if verified else \
        "No allergens declared." if not unknown else ""
    if unknown:
        text = f"{text} The menu data does not label {', '.join(unknown)}, so it cannot be verified.".strip()
        warnings.append(text)
    record("allergens", "Listed allergens", [v for v in per_dish if v.code == "ALLERGEN_CONFLICT"], text,
           "unknown" if unknown else "pass")
    if rest:
        found = check_restaurant(rest, ctx.city)
        if len({ln.dish.restaurant_id for ln in lines}) > 1:
            found.append(Violation("RESTAURANT_CONFLICT", "All items must come from one restaurant."))
        in_hours = within_hours(rest.open_hours)
        if not in_hours:
            warnings.append(f"{rest.name} lists its hours as {rest.open_hours} IST, and it is outside them now. "
                            "The catalogue still marks it open.")
        record("restaurant", "Restaurant", found, f"{rest.name} is open and delivers in {ctx.city}."
               if in_hours else warnings[-1], "pass" if in_hours else "attention")
    record("quantity", "Quantities", [Violation("INVALID_QUANTITY", f"{ln.dish.name}: quantity must be 1 to "
           f"{settings.max_quantity_per_item}.", ln.dish.id) for ln in lines
           if not 1 <= ln.quantity <= settings.max_quantity_per_item], "All quantities are valid.")

    extra: list[dict[str, str]] = []
    cap = limits.get("max_total")
    over_cap = [Violation("OVER_ORDER_LIMIT", f"Total ₹{total:,} is over the ₹{cap:,} limit set for this order.")] \
        if cap and total > cap else []
    if budget_inr and total > budget_inr:
        extra.append({"code": "OVER_BUDGET", "message": f"₹{total:,} is ₹{total - budget_inr:,} over your usual budget "
                                                        f"of ₹{budget_inr:,}."})
    if total > settings.high_value_threshold_inr:
        extra.append({"code": "HIGH_VALUE", "message": f"₹{total:,} is above ₹{settings.high_value_threshold_inr:,}, so "
                                                       "this order needs a second approval."})
    ok = f"₹{total:,} is within the ₹{min(x for x in (cap, budget_inr) if x):,} limit." if cap or budget_inr else \
        f"Total ₹{total:,}; no budget set."
    record("budget", "Budget", over_cap, extra[0]["message"] if extra else ok, "attention" if extra else "pass")

    deadline, eta = limits.get("max_eta_minutes"), prep + travel
    record("eta", "Delivery time", [Violation("ETA_EXCEEDED", f"Estimated {eta} min is past the {deadline} min "
           "deadline.")] if deadline and eta > deadline else [],
           f"Estimated {eta} min: {prep} preparing, {travel} travelling {km} km.")
    return Assessment(total, prep, travel, km, violations, extra, warnings, checks)


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                                     default=str).encode()).hexdigest()


def cart_fingerprint(cart_id: str, version: int, ctx: UserContext, lines: list[Line], limits: dict[str, Any]) -> str:
    """Binds everything approval depends on: owner, items, prices, address, restrictions and limits."""
    return canonical_hash({
        "cart": cart_id, "version": version, "user": ctx.user_id, "limits": limits,
        "address": [ctx.address_line, ctx.city, ctx.lat, ctx.lng],
        "items": sorted([ln.dish.id, ln.quantity, ln.dish.price_inr] for ln in lines),
        "eaters": sorted([ln.dish.id, sorted(e.diets), sorted(e.allergens)] for ln in lines for e in ln.eaters)})


def build_passport(cart_version: int, cart_hash: str, a: Assessment) -> dict[str, Any]:
    body = {"checks": a.checks, "cart_version": cart_version, "cart_hash": cart_hash, "total_inr": a.total_inr,
            "eta_minutes": a.eta_minutes, "validated_at": now().isoformat(timespec="seconds"),
            "disclaimer": DISCLAIMER}
    return body | {"passport_hash": canonical_hash(body)}


def verify_passport(passport: dict[str, Any]) -> bool:
    return canonical_hash({k: v for k, v in passport.items() if k != "passport_hash"}) == passport.get("passport_hash")
