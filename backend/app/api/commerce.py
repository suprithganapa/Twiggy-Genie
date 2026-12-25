import asyncio
from collections.abc import AsyncIterator
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import carts, catalog, memory, orders
from ..db import Session
from ..optimizer import WEIGHTS, Craving, browse, optimize, pareto
from ..security import limiter
from ..shield import check_dish, restrictions_of
from ..suitability import Goal, Occasion
from ..telemetry import audit
from .deps import SSE_HEADERS, CurrentUser, Db, sse

router = APIRouter(prefix="/api")


class AddItem(BaseModel):
    dish_id: str
    quantity: int = 1
    replace_cart: bool = False


class Quantity(BaseModel):
    quantity: int


class Place(BaseModel):
    confirmation_id: str


class CravingIn(BaseModel):
    query: str | None = Field(default=None, max_length=80)
    cuisine: str | None = None
    min_spice: int | None = Field(default=None, ge=0, le=5)
    max_spice: int | None = Field(default=None, ge=0, le=5)
    max_total: int | None = Field(default=None, gt=0)
    max_eta_minutes: int | None = Field(default=None, gt=0)


class MatchesIn(CravingIn):
    restaurant_id: str | None = Field(default=None, max_length=20)
    occasion: Occasion | None = None
    goals: list[Goal] = Field(default_factory=list, max_length=4)
    goal_level: int | None = Field(default=None, ge=1, le=3)
    exclude_words: list[str] = Field(default_factory=list, max_length=5)
    exclude_cuisines: list[str] = Field(default_factory=list, max_length=8)
    exclude_dish_ids: list[str] = Field(default_factory=list, max_length=100)
    portions: int = Field(default=1, ge=1, le=50)
    sort: Literal["relevance", "price", "rating", "time"] = "relevance"
    offset: int = Field(default=0, ge=0, le=500)
    limit: int = Field(default=9, ge=1, le=12)


@router.post("/matches", tags=["catalogue"])
async def matches(body: MatchesIn, user: CurrentUser, db: Db) -> dict[str, Any]:
    """The next page of "more matches". No model and no agent: the same rules and score as a recommendation, on the menus
    already in memory. The order's own limits always apply, whatever the page asks for."""
    limiter.check(f"matches:{user.user_id}", 90)
    limits = await carts.limits_of(db, user)
    c = Craving(query=body.query, cuisine=body.cuisine, restaurant_id=body.restaurant_id, min_spice=body.min_spice,
                max_spice=body.max_spice, max_total=_tighter(body.max_total, limits.get("max_total")),
                max_eta_minutes=_tighter(body.max_eta_minutes, limits.get("max_eta_minutes")), portions=body.portions,
                exclude_dish_ids=tuple(body.exclude_dish_ids), exclude_words=tuple(body.exclude_words),
                occasion=body.occasion, goals=tuple(body.goals), goal_level=body.goal_level,
                exclude_cuisines=tuple(body.exclude_cuisines))
    return browse(await catalog.city_offers(db, user), restrictions_of(user, limits), c, await memory.taste(db, user),
                  body.sort, body.offset, body.limit)


def _tighter(a: int | None, b: int | None) -> int | None:
    return min(filter(None, (a, b)), default=None)


@router.get("/restaurants", tags=["catalogue"])
async def restaurants(
    user: CurrentUser, db: Db, query: str | None = None, cuisine: str | None = None, city: str | None = None,
    min_rating: float | None = Query(None, ge=0, le=5), max_price: int | None = Query(None, gt=0),
    veg_only: bool = False, min_spice: int | None = Query(None, ge=0, le=5),
    max_spice: int | None = Query(None, ge=0, le=5), max_eta_minutes: int | None = Query(None, gt=0),
    include_closed: bool = False, limit: int = Query(20, ge=1, le=50),
) -> dict[str, Any]:
    return await catalog.search(
        db, user, query=query, cuisine=cuisine, city=city, min_rating=min_rating, max_price=max_price,
        veg_only=veg_only, min_spice=min_spice, max_spice=max_spice, max_eta_minutes=max_eta_minutes,
        include_closed=include_closed, limit=limit, limits=await carts.limits_of(db, user))


@router.get("/restaurants/{restaurant_id}/menu", tags=["catalogue"])
async def get_menu(restaurant_id: str, user: CurrentUser, db: Db, only_compatible: bool = False) -> dict[str, Any]:
    return await catalog.menu(db, user, restaurant_id, only_compatible=only_compatible,
                              limits=await carts.limits_of(db, user))


@router.post("/constellation", tags=["catalogue"])
async def constellation(body: CravingIn, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Up to 42 valid dishes with the same score the recommendation engine uses. Distance from centre = 1 - score."""
    offers = await catalog.city_offers(db, user)
    r, taste = restrictions_of(user, await carts.limits_of(db, user)), await memory.taste(db, user)
    c = Craving(body.query, body.cuisine, None, body.min_spice, body.max_spice, body.max_total, body.max_eta_minutes)
    plan = optimize(offers, r, c, taste, top=42)
    pool = [o for o in offers if not check_dish(o.dish, r)]
    front = pareto(pool) if pool else set()
    nodes = []
    if plan.recommendations:
        scores = [m["score"] for m in plan.recommendations]
        lo, hi = min(scores), max(scores)
        for m in plan.recommendations:
            nodes.append(m["items"][0] | {"score": m["score"], "score_breakdown": m["score_breakdown"],
                                          "relevance": round((m["score"] - lo) / (hi - lo), 3) if hi > lo else 1.0,
                                          "pareto": m["items"][0]["dish_id"] in front})
    return {"nodes": nodes, "valid": plan.valid, "considered": plan.considered, "rejected": plan.rejected,
            "negotiation": plan.negotiation, "weights": WEIGHTS}


@router.get("/cart", tags=["cart"])
async def view_cart(user: CurrentUser, db: Db) -> dict[str, Any]:
    return await carts.view(db, user)


@router.post("/cart/items", tags=["cart"])
async def add_item(body: AddItem, user: CurrentUser, db: Db) -> dict[str, Any]:
    out = await carts.add(db, user, body.dish_id, body.quantity, body.replace_cart)
    await db.commit()
    return out


@router.patch("/cart/items/{dish_id}", tags=["cart"])
async def change_item(dish_id: str, body: Quantity, user: CurrentUser, db: Db) -> dict[str, Any]:
    out = await carts.set_quantity(db, user, dish_id, body.quantity)
    await db.commit()
    return out


@router.delete("/cart", tags=["cart"])
async def clear_cart(user: CurrentUser, db: Db) -> dict[str, Any]:
    out = await carts.clear(db, user)
    await db.commit()
    return out


@router.post("/orders/preview", tags=["orders"])
async def preview(user: CurrentUser, db: Db) -> dict[str, Any]:
    out = await orders.preview(db, user)
    await db.commit()
    return out


@router.post("/orders", tags=["orders"])
async def place(body: Place, user: CurrentUser, db: Db) -> dict[str, Any]:
    out = await orders.place(db, user, body.confirmation_id)
    await db.commit()
    await audit("ORDER_PLACED" if out["order_placed"] else "EXTRA_APPROVAL_REQUIRED", user_id=user.user_id,
                user_kind=user.kind, tool="rest")
    return out


@router.get("/orders", tags=["orders"])
async def history(user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    return await orders.history(db, user)


@router.get("/orders/{order_id}", tags=["orders"])
async def track(order_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    out = await orders.track(db, user, order_id)
    await db.commit()
    return out


@router.post("/orders/{order_id}/cancel", tags=["orders"])
async def cancel(order_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    out = await orders.cancel(db, user, order_id)
    await db.commit()
    return out


@router.get("/orders/{order_id}/stream", tags=["orders"])
async def stream(order_id: str, request: Request, user: CurrentUser, db: Db) -> StreamingResponse:
    first = await orders.track(db, user, order_id)  # ownership is checked before the stream opens
    await db.commit()

    async def events() -> AsyncIterator[str]:
        last = first
        yield sse("order", first)
        while last["status"] not in ("DELIVERED", "CANCELLED") and not await request.is_disconnected():
            await asyncio.sleep(1)
            async with Session.begin() as s:
                current = await orders.track(s, user, order_id)
            if current["status"] != last["status"]:
                last = current
                yield sse("order", current)
            else:
                yield ": keep-alive\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)
