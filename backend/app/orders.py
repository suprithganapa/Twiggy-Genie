"""Preview -> confirm -> place, plus the persistent delivery simulator.

Why the confirmation id lives here and not in a prompt: a model can be talked into skipping an instruction, but it
cannot produce a 256-bit secret that this module never issued. `place` re-derives everything it needs from the
database under row locks, so the only thing a caller can influence is *which* valid preview it redeems.
"""

import asyncio
import logging
import secrets
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, event, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .accounts import UserContext
from .carts import cart_items, cart_lines, lock_cart, reject, touch
from .config import settings
from .db import Session
from .errors import DomainError
from .models import Cart, CartItem, Confirmation, GroupSession, Order, OrderItem, OrderStatusEvent, now
from .security import digest
from .shield import Assessment, assess, build_passport, cart_fingerprint

log = logging.getLogger("twiggy")
LIFECYCLE = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
CANCELLABLE = ("PLACED", "ACCEPTED")  # once the kitchen starts cooking, the order is committed


async def _evaluate(db: AsyncSession, ctx: UserContext, cart: Cart) -> tuple[list[CartItem], str, Assessment]:
    items = await cart_items(db, cart.id)
    if not items:
        raise DomainError("CART_EMPTY", "Your cart is empty. Add a dish first.", status=409)
    lines = await cart_lines(db, ctx, cart, items)
    budget = ctx.budget_inr if cart.group_id is None else None  # groups enforce each person's budget instead
    result = assess(ctx, lines, cart.constraints, budget)
    if result.violations:
        raise reject(result.violations)
    return items, cart_fingerprint(cart.id, cart.version, ctx, lines, cart.constraints), result


async def _issue(db: AsyncSession, ctx: UserContext, cart: Cart, cart_hash: str, a: Assessment,
                 stage: int) -> tuple[str, Confirmation]:
    await db.execute(update(Confirmation).where(Confirmation.cart_id == cart.id, Confirmation.consumed_at.is_(None),
                                                Confirmation.invalidated_at.is_(None)).values(invalidated_at=now()))
    raw = "cnf_" + secrets.token_urlsafe(32)
    conf = Confirmation(id_hash=digest(raw), user_id=ctx.user_id, cart_id=cart.id, cart_version=cart.version,
                        cart_hash=cart_hash, total_inr=a.total_inr, stage=stage,
                        extra_approval_reasons=a.extra_approval,
                        passport=build_passport(cart.version, cart_hash, a),
                        expires_at=now() + timedelta(seconds=settings.confirmation_ttl_seconds))
    db.add(conf)
    await db.flush()
    return raw, conf


async def preview(db: AsyncSession, ctx: UserContext, group_id: str | None = None) -> dict[str, Any]:
    cart = await lock_cart(db, ctx.user_id, group_id)
    items, cart_hash, a = await _evaluate(db, ctx, cart)
    raw, conf = await _issue(db, ctx, cart, cart_hash, a, stage=1)
    rest = items[0].dish.restaurant
    return {"confirmation_id": raw, "expires_at": conf.expires_at.isoformat(timespec="seconds"),
            "expires_in_seconds": settings.confirmation_ttl_seconds, "total_inr": a.total_inr,
            "eta_minutes": a.eta_minutes, "prep_minutes": a.prep_minutes, "travel_minutes": a.travel_minutes,
            "distance_km": a.distance_km, "restaurant_id": rest.id, "restaurant_name": rest.name,
            "items": [{"dish_id": i.dish_id, "name": i.dish.name, "quantity": i.quantity,
                       "unit_price_inr": i.dish.price_inr, "line_total_inr": i.quantity * i.dish.price_inr}
                      for i in items],
            "delivery_address": {"line": ctx.address_line, "city": ctx.city},
            "requires_additional_confirmation": bool(a.extra_approval),
            "additional_confirmation_reasons": a.extra_approval, "warnings": a.warnings, "trust_passport": conf.passport}


async def place(db: AsyncSession, ctx: UserContext, confirmation_id: str,
                group_id: str | None = None) -> dict[str, Any]:
    id_hash = digest(confirmation_id.strip())
    invalid = DomainError("INVALID_CONFIRMATION", "That confirmation id is not valid. Call preview_order to get one.",
                          status=403)
    # Same answer for "does not exist" and "belongs to someone else".
    found = await db.scalar(select(Confirmation).where(Confirmation.id_hash == id_hash,
                                                       Confirmation.user_id == ctx.user_id))
    if not found:
        raise invalid
    # Lock order is always cart, then confirmation. Cart edits do the same, so the two cannot deadlock.
    cart = await db.get(Cart, found.cart_id, with_for_update=True, populate_existing=True)
    conf = await db.get(Confirmation, id_hash, with_for_update=True, populate_existing=True)
    if not cart or not conf or cart.group_id != group_id:  # a group preview can only be redeemed by its group
        raise invalid
    if conf.consumed_at:
        existing = await db.scalar(select(Order.id).where(Order.confirmation_hash == id_hash))
        raise DomainError("CONFIRMATION_ALREADY_USED", "That confirmation was already used. No new order was placed.",
                          status=409, order_id=existing)
    if conf.invalidated_at or conf.cart_version != cart.version:
        raise DomainError("CONFIRMATION_INVALIDATED", "The cart changed after that preview. Call preview_order again.",
                          status=409)
    if conf.expires_at <= now():
        raise DomainError("CONFIRMATION_EXPIRED", "That confirmation has expired. Call preview_order again.",
                          status=410)
    items, cart_hash, a = await _evaluate(db, ctx, cart)  # policies run again, on current data
    if not secrets.compare_digest(cart_hash, conf.cart_hash) or a.total_inr != conf.total_inr:
        raise DomainError("CONFIRMATION_INVALIDATED", "Your profile, address or prices changed after that preview. "
                          "Call preview_order again.", status=409)
    conf.consumed_at = now()
    if a.extra_approval and conf.stage == 1:
        raw, second = await _issue(db, ctx, cart, cart_hash, a, stage=2)
        return {"status": "ADDITIONAL_CONFIRMATION_REQUIRED", "order_placed": False, "order": None,
                "confirmation_id": raw, "expires_at": second.expires_at.isoformat(timespec="seconds"),
                "reasons": a.extra_approval, "total_inr": a.total_inr,
                "message": "Order NOT placed. " + " ".join(r["message"] for r in a.extra_approval) + " Ask the user "
                           "to approve this again, then call place_order with this new confirmation_id."}
    placed = now()
    order = Order(user_id=ctx.user_id, group_id=cart.group_id, restaurant_id=items[0].dish.restaurant_id,
                  confirmation_hash=id_hash, total_inr=a.total_inr, eta_minutes=a.eta_minutes,
                  prep_minutes=a.prep_minutes, travel_minutes=a.travel_minutes, passport=conf.passport,
                  delivery_address={"line": ctx.address_line, "city": ctx.city, "lat": ctx.lat, "lng": ctx.lng},
                  placed_at=placed, next_transition_at=placed + timedelta(seconds=settings.sim_accept_after_s))
    db.add(order)
    event.listen(db.sync_session, "after_commit", _placed, once=True)   # start the simulator once the order is real
    await db.flush()
    db.add_all([OrderItem(order_id=order.id, dish_id=i.dish_id, name=i.dish.name, unit_price_inr=i.dish.price_inr,
                          quantity=i.quantity) for i in items])
    db.add(OrderStatusEvent(order_id=order.id, status="PLACED", at=placed))
    await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    if cart.group_id:
        await db.execute(update(GroupSession).where(GroupSession.id == cart.group_id)
                         .values(status="ordered", order_id=order.id, revision=GroupSession.revision + 1))
    cart.constraints = {}
    await touch(db, cart)
    return {"status": "PLACED", "order_placed": True, "order": order_view(await _reload(db, order.id)),
            "confirmation_id": None, "expires_at": None, "reasons": [], "total_inr": a.total_inr,
            "message": f"Order {order.id} placed for ₹{a.total_inr}. Estimated {a.eta_minutes} minutes."}


async def _reload(db: AsyncSession, order_id: str) -> Order:
    return (await db.scalars(select(Order).where(Order.id == order_id)
                             .execution_options(populate_existing=True))).unique().one()


# ---- lifecycle ------------------------------------------------------------------------------

def schedule(o: Order) -> dict[str, datetime]:
    cook = o.placed_at + timedelta(seconds=settings.sim_prepare_after_s)
    out = cook + timedelta(seconds=o.prep_minutes * 60 / settings.sim_speedup)
    return {"PLACED": o.placed_at, "ACCEPTED": o.placed_at + timedelta(seconds=settings.sim_accept_after_s),
            "PREPARING": cook, "OUT_FOR_DELIVERY": out,
            "DELIVERED": out + timedelta(seconds=o.travel_minutes * 60 / settings.sim_speedup)}


def order_view(o: Order) -> dict[str, Any]:
    plan = schedule(o)
    return {"order_id": o.id, "status": o.status, "restaurant_id": o.restaurant_id,
            "restaurant_name": o.restaurant.name, "total_inr": o.total_inr, "eta_minutes": o.eta_minutes,
            "placed_at": o.placed_at.isoformat(timespec="seconds"),
            "items": [{"dish_id": i.dish_id, "name": i.name, "quantity": i.quantity,
                       "unit_price_inr": i.unit_price_inr, "line_total_inr": i.quantity * i.unit_price_inr}
                      for i in sorted(o.items, key=lambda i: i.dish_id)],
            "delivery_address": {"line": o.delivery_address["line"], "city": o.delivery_address["city"]},
            "timeline": [{"status": e.status, "at": e.at.isoformat(timespec="seconds")} for e in o.events],
            "expected": {s: t.isoformat(timespec="seconds") for s, t in plan.items()} if o.status != "CANCELLED" else {},
            "can_cancel": o.status in CANCELLABLE, "simulated": True}


async def advance(db: AsyncSession, o: Order) -> bool:
    """Apply every transition that is due. Driven by stored timestamps, so a restart loses nothing."""
    changed, plan = False, schedule(o)
    while o.next_transition_at and o.next_transition_at <= now():
        o.status = LIFECYCLE[LIFECYCLE.index(o.status) + 1]
        db.add(OrderStatusEvent(order_id=o.id, status=o.status, at=plan[o.status]))
        step = LIFECYCLE.index(o.status) + 1
        o.next_transition_at = plan[LIFECYCLE[step]] if step < len(LIFECYCLE) else None
        changed = True
    if changed:
        await db.flush()
    return changed


_wake: asyncio.Event | None = None


def _placed(_: Any = None) -> None:
    if _wake:
        _wake.set()


async def run_simulator() -> None:
    """Move orders along when they are due, and sleep in between.

    With nothing on the way it makes no queries at all. A serverless database can then sleep too: polling each second
    would use up Neon's free monthly hours in about 16 days.
    """
    global _wake
    _wake = asyncio.Event()
    while True:
        _wake.clear()
        try:
            due = await simulator_tick()
            wait = None if due is None else max(1.0, (due - now()).total_seconds())
        except Exception:
            log.exception("simulator tick failed")
            wait = 10.0
        try:
            await asyncio.wait_for(_wake.wait(), wait)
        except TimeoutError:
            pass


async def simulator_tick() -> datetime | None:
    """Apply what is due. Returns when the next step of any order is due, or None if there is none."""
    async with Session.begin() as db:
        due = (await db.scalars(select(Order).where(Order.next_transition_at <= now()).limit(200)
                                .with_for_update(skip_locked=True, of=Order))).unique().all()
        for o in due:
            await advance(db, o)
        return await db.scalar(select(func.min(Order.next_transition_at)))


async def _own_order(db: AsyncSession, ctx: UserContext, order_id: str | None) -> Order:
    stmt = select(Order).where(Order.user_id == ctx.user_id)
    stmt = stmt.where(Order.id == order_id.strip()) if order_id else stmt.order_by(Order.placed_at.desc()).limit(1)
    o = (await db.scalars(stmt.with_for_update(of=Order).execution_options(populate_existing=True))).unique().first()
    if not o:
        raise DomainError("ORDER_NOT_FOUND", "No such order on this account." if order_id else
                          "You have not placed an order yet.", status=404)
    return o


async def track(db: AsyncSession, ctx: UserContext, order_id: str | None = None) -> dict[str, Any]:
    o = await _own_order(db, ctx, order_id)
    if await advance(db, o):
        o = await _reload(db, o.id)
    return order_view(o)


async def cancel(db: AsyncSession, ctx: UserContext, order_id: str | None = None) -> dict[str, Any]:
    o = await _own_order(db, ctx, order_id)
    await advance(db, o)
    if o.status not in CANCELLABLE:
        raise DomainError("NOT_CANCELLABLE", f"This order is {o.status.replace('_', ' ').lower()}. Orders can be "
                          "cancelled only before the kitchen starts preparing them.", status=409, order_status=o.status)
    o.status, o.next_transition_at = "CANCELLED", None
    db.add(OrderStatusEvent(order_id=o.id, status="CANCELLED"))
    await db.flush()
    return order_view(await _reload(db, o.id))


async def history(db: AsyncSession, ctx: UserContext, limit: int = 20) -> list[dict[str, Any]]:
    rows = (await db.scalars(select(Order).where(Order.user_id == ctx.user_id).order_by(Order.placed_at.desc())
                             .limit(limit))).unique().all()
    return [order_view(o) for o in rows]
