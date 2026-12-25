import asyncio
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import carts, catalog, memory, orders
from ..db import Session
from ..optimizer import WEIGHTS, Craving, optimize, pareto
from ..shield import check_dish, restrictions_of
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
