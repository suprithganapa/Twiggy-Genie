"""Read side of the catalogue. Descriptions are deliberately absent from every value returned here."""

import re
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .accounts import UserContext
from .config import settings
from .errors import DomainError
from .geo import within_hours
from .models import Dish, DishAllergen, Restaurant
from .shield import Restrictions, check_dish, check_restaurant, restrictions_of, travel_to

CUISINES = ("Biryani", "Chinese", "Desserts", "Healthy", "North Indian", "Seafood", "South Indian", "Street Food")


def base_name(name: str) -> str:
    return re.sub(r" \((Combo|Large|Regular|Special)\)$", "", name)


def stem(word: str) -> str:
    return word[:-3] + "y" if word.endswith("ies") and len(word) > 4 else word[:-1] if len(word) > 3 and \
        word.endswith("s") and not word.endswith("ss") else word


def words(text: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[a-z]+", text.lower())]


def matches(query: str, name: str) -> bool:
    have = set(words(name))
    return all(w in have for w in words(query))


@dataclass(frozen=True, slots=True)
class Kitchen:
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    open_hours: str
    lat: float
    lng: float


@dataclass(frozen=True, slots=True)
class MenuDish:
    id: str
    name: str
    restaurant_id: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    price_inr: int
    prep_minutes: int
    rating: float
    allergens: frozenset[str]
    restaurant: Kitchen


@dataclass(frozen=True)
class Offer:
    """A dish as seen from one address: price and quality plus the delivery time to that address."""
    dish: Dish | MenuDish
    distance_km: float
    travel_minutes: int

    @property
    def eta(self) -> int:
        return self.dish.prep_minutes + self.travel_minutes


def dish_view(d: Dish | MenuDish, restrictions: Restrictions | None = None, eta: int | None = None) -> dict[str, Any]:
    blocked = check_dish(d, restrictions) if restrictions else []
    return {"dish_id": d.id, "name": d.name, "restaurant_id": d.restaurant_id, "restaurant_name": d.restaurant.name,
            "cuisine": d.restaurant.cuisine, "price_inr": d.price_inr, "veg_type": d.veg_type,
            "jain_friendly": d.jain_friendly, "spice_level": d.spice_level, "allergens": sorted(d.allergens),
            "rating": d.rating, "restaurant_rating": d.restaurant.rating, "prep_minutes": d.prep_minutes,
            "eta_minutes": eta, "compatible": not blocked, "blocked_reasons": [v.message for v in blocked]}


_menus: dict[str, tuple[float, list[MenuDish]]] = {}


async def city_menu(db: AsyncSession, city: str) -> list[MenuDish]:
    """Every dish of the city's open kitchens, kept in memory for `catalogue_cache_seconds`.

    It is used to suggest, never to decide: adding to the cart, previewing and placing read the dish and its kitchen from
    the database, so a kitchen that closed a moment ago can be suggested for a minute but not ordered from.
    """
    if (kept := _menus.get(city)) and kept[0] > time.monotonic():
        return kept[1]
    k_cols = [getattr(Restaurant, k) for k in Kitchen.__slots__]
    kitchens = {row.id: Kitchen(**row._mapping) for row in await db.execute(
        select(*k_cols).where(Restaurant.city == city, Restaurant.is_open))}
    if not kitchens:
        return []
    allergens: dict[str, set[str]] = {}
    for dish_id, code in await db.execute(select(DishAllergen.dish_id, DishAllergen.allergen).join(
            Dish, Dish.id == DishAllergen.dish_id).where(Dish.restaurant_id.in_(kitchens))):
        allergens.setdefault(dish_id, set()).add(code)
    d_cols = [getattr(Dish, k) for k in MenuDish.__slots__ if k not in ("allergens", "restaurant")]
    menu = [MenuDish(**row._mapping, allergens=frozenset(allergens.get(row.id, ())), restaurant=kitchens[row.restaurant_id])
            for row in await db.execute(select(*d_cols).where(Dish.restaurant_id.in_(kitchens)).order_by(Dish.id))]
    _menus[city] = (time.monotonic() + settings.catalogue_cache_seconds, menu)
    return menu


async def city_offers(db: AsyncSession, ctx: UserContext) -> list[Offer]:
    """All dishes orderable from this address."""
    rows = await city_menu(db, ctx.city)
    travel: dict[str, tuple[float, int]] = {}
    offers = []
    for d in rows:
        if d.restaurant_id not in travel:
            travel[d.restaurant_id] = travel_to(ctx, d.restaurant)
        if not check_restaurant(d.restaurant, ctx.city):
            offers.append(Offer(d, *travel[d.restaurant_id]))
    return offers


async def get_dish(db: AsyncSession, dish_id: str) -> Dish:
    dish = await db.get(Dish, dish_id.strip().upper())
    if not dish:
        raise DomainError("DISH_NOT_FOUND", f"No dish with id '{dish_id[:20]}'.", status=404)
    return dish


async def get_restaurant(db: AsyncSession, restaurant_id: str) -> Restaurant:
    rest = await db.get(Restaurant, restaurant_id.strip().upper())
    if not rest:
        raise DomainError("RESTAURANT_NOT_FOUND", f"No restaurant with id '{restaurant_id[:20]}'.", status=404)
    return rest


async def menu(db: AsyncSession, ctx: UserContext, restaurant_id: str, *, only_compatible: bool = False,
               max_price: int | None = None, max_spice: int | None = None, min_spice: int | None = None,
               limits: dict[str, Any] | None = None) -> dict[str, Any]:
    rest = await get_restaurant(db, restaurant_id)
    km, travel = travel_to(ctx, rest)
    r = restrictions_of(ctx, limits)
    dishes = (await db.scalars(select(Dish).where(Dish.restaurant_id == rest.id).order_by(Dish.id))).unique().all()
    views = [dish_view(d, r, d.prep_minutes + travel) for d in dishes
             if (max_price is None or d.price_inr <= max_price) and (max_spice is None or d.spice_level <= max_spice)
             and (min_spice is None or d.spice_level >= min_spice)]
    if only_compatible:
        views = [v for v in views if v["compatible"]]
    return {"restaurant": restaurant_view(rest, ctx, km, travel), "dishes": views, "total_dishes": len(dishes)}


def restaurant_view(r: Restaurant, ctx: UserContext, km: float, travel: int) -> dict[str, Any]:
    return {"restaurant_id": r.id, "name": r.name, "city": r.city, "cuisine": r.cuisine, "rating": r.rating,
            "price_band": r.price_band, "is_open": r.is_open, "open_hours": r.open_hours,
            "within_listed_hours": within_hours(r.open_hours), "deliverable": not check_restaurant(r, ctx.city),
            "distance_km": km, "travel_minutes": travel}


async def search(db: AsyncSession, ctx: UserContext, *, query: str | None = None, cuisine: str | None = None,
                 city: str | None = None, min_rating: float | None = None, max_price: int | None = None,
                 veg_only: bool = False, min_spice: int | None = None, max_spice: int | None = None,
                 max_eta_minutes: int | None = None, include_closed: bool = False, limit: int = 20,
                 limits: dict[str, Any] | None = None) -> dict[str, Any]:
    """Restaurants with at least one dish that passes every filter *and* this user's restrictions."""
    stmt = select(Restaurant).where(Restaurant.city.ilike(city.strip().replace("%", "") if city else ctx.city))
    if not include_closed:
        stmt = stmt.where(Restaurant.is_open)
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip().replace('%', '')}%"))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    rests = {r.id: r for r in (await db.scalars(stmt)).all()}
    dishes = (await db.scalars(select(Dish).where(Dish.restaurant_id.in_(rests)).order_by(Dish.id))).unique().all()
    r = restrictions_of(ctx, limits)
    hits: dict[str, list[tuple[Dish, int]]] = {}
    blocked = 0
    travel = {rid: travel_to(ctx, rest) for rid, rest in rests.items()}
    for d in dishes:
        eta = d.prep_minutes + travel[d.restaurant_id][1]
        if query and not matches(query, d.name) and not matches(query, d.restaurant.name) \
                and not matches(query, d.restaurant.cuisine):
            continue
        if (max_price is not None and d.price_inr > max_price) or (veg_only and d.veg_type != "veg") \
                or (min_spice is not None and d.spice_level < min_spice) \
                or (max_spice is not None and d.spice_level > max_spice) \
                or (max_eta_minutes is not None and eta > max_eta_minutes):
            continue
        if check_dish(d, r):
            blocked += 1
            continue
        hits.setdefault(d.restaurant_id, []).append((d, eta))
    out = []
    for rid, found in hits.items():
        km, mins = travel[rid]
        found.sort(key=lambda x: (-x[0].rating, x[0].price_inr, x[0].id))
        out.append(restaurant_view(rests[rid], ctx, km, mins) | {
            "matching_dishes": len(found), "fastest_eta_minutes": min(e for _, e in found),
            "price_from_inr": min(d.price_inr for d, _ in found),
            "top_dishes": [dish_view(d, None, e) for d, e in found[:3]]})
    out.sort(key=lambda x: (not x["is_open"], -x["rating"], x["distance_km"]))
    return {"restaurants": out[:limit], "total_matches": len(out), "dishes_blocked_by_restrictions": blocked,
            "applied_restrictions": {"diet": sorted(r.diets), "allergens": sorted(r.allergens)}}
