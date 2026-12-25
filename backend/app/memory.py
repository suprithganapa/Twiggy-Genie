"""Transparent taste memory. Learned from completed orders, visible, editable, deletable. Never infers diet or allergy."""

from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .accounts import UserContext
from .catalog import CUISINES, base_name
from .errors import DomainError
from .models import Dish, Order, Preference
from .optimizer import Taste

KINDS = ("cuisine", "dish", "restaurant", "spice")


async def profile(db: AsyncSession, ctx: UserContext) -> dict[str, Any]:
    orders = (await db.scalars(select(Order).where(Order.user_id == ctx.user_id, Order.status != "CANCELLED",
                                                   Order.group_id.is_(None))
                               .order_by(Order.placed_at.desc()).limit(30))).unique().all()
    saved = (await db.scalars(select(Preference).where(Preference.user_id == ctx.user_id))).all()
    forgotten = {(p.kind, p.value) for p in saved if p.source == "forgotten"}
    counts: dict[str, Counter[str]] = {k: Counter() for k in KINDS}
    labels: dict[str, str] = {}
    spices: list[int] = []
    ids = {i.dish_id for o in orders for i in o.items}
    dishes = {d.id: d for d in (await db.scalars(select(Dish).where(Dish.id.in_(ids)))).unique().all()} if ids else {}
    for o in orders:
        counts["cuisine"][o.restaurant.cuisine] += 1
        counts["restaurant"][o.restaurant_id] += 1
        labels[o.restaurant_id] = o.restaurant.name
        for i in o.items:
            counts["dish"][base_name(i.name)] += i.quantity
            spices.append(dishes[i.dish_id].spice_level)
    items = [{"kind": p.kind, "value": p.value, "label": labels.get(p.value, p.value), "source": "explicit",
              "evidence": "You told Genie"} for p in saved if p.source == "explicit"]
    told = {(i["kind"], i["value"]) for i in items}
    for kind in ("cuisine", "dish", "restaurant"):
        for value, n in counts[kind].most_common(3):
            if (kind, value) not in forgotten | told:
                items.append({"kind": kind, "value": value, "label": labels.get(value, value), "source": "inferred",
                              "evidence": f"{n} {'portion' if kind == 'dish' else 'order'}{'s' if n != 1 else ''}"})
    if spices and ("spice", "average") not in forgotten and not any(k == "spice" for k, _ in told):
        avg = round(sum(spices) / len(spices), 1)
        items.append({"kind": "spice", "value": "average", "label": f"Around {avg} of 5", "source": "inferred",
                      "evidence": f"{len(spices)} dish{'es' if len(spices) != 1 else ''}", "level": avg})
    totals = [o.total_inr for o in orders]
    return {"items": items, "orders_considered": len(orders),
            "typical_spend_inr": {"low": min(totals), "high": max(totals)} if totals else None}


async def taste(db: AsyncSession, ctx: UserContext) -> Taste:
    items = (await profile(db, ctx))["items"]

    def of(kind: str) -> tuple[str, ...]:
        return tuple(i["value"] for i in items if i["kind"] == kind)
    spice = next((float(i.get("level", i["value"])) for i in items if i["kind"] == "spice"), None)
    return Taste(of("cuisine"), of("dish"), of("restaurant"), spice)


async def remember(db: AsyncSession, ctx: UserContext, kind: str, value: str, source: str) -> None:
    if kind not in KINDS or (source == "explicit" and kind == "cuisine" and value not in CUISINES) or \
            (source == "explicit" and kind == "spice" and value not in "012345"):
        raise DomainError("INVALID_PREFERENCE", "That is not a preference Genie can store.", status=422)
    await db.execute(insert(Preference).values(user_id=ctx.user_id, kind=kind, value=value[:80], source=source)
                     .on_conflict_do_update(index_elements=["user_id", "kind", "value"], set_={"source": source}))


async def usual(db: AsyncSession, ctx: UserContext) -> dict[str, Any] | None:
    """The basket ordered most often (latest wins a tie). Prices and safety are re-checked when it is re-added."""
    orders = (await db.scalars(select(Order).where(Order.user_id == ctx.user_id, Order.status != "CANCELLED",
                                                   Order.group_id.is_(None))
                               .order_by(Order.placed_at.desc()).limit(30))).unique().all()
    if not orders:
        return None
    baskets = Counter(tuple(sorted((i.dish_id, i.quantity) for i in o.items)) for o in orders)
    top = max(baskets.values())
    best = next(o for o in orders if baskets[tuple(sorted((i.dish_id, i.quantity) for i in o.items))] == top)
    return {"restaurant_name": best.restaurant.name, "times_ordered": top, "past_total_inr": best.total_inr,
            "items": [{"dish_id": i.dish_id, "name": i.name, "quantity": i.quantity} for i in best.items]}
