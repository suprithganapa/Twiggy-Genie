"""Genie Together: one kitchen, several people, everyone's own rules.

Each person's diet, allergens and budget are private. Others see a name, what was ordered and the split of the bill.
A shared dish must satisfy everybody who shares it, and a refusal never says whose rule caused it.
"""

import secrets
from datetime import timedelta
from typing import Any

from ortools.sat.python import cp_model
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import orders
from .accounts import Diet, UserContext, load_context
from .allergens import canonical_set
from .carts import lock_cart, touch
from .catalog import CUISINES, Offer, city_offers, dish_view, get_dish
from .config import settings
from .errors import DomainError
from .models import CartItem, Dish, GroupAllocation, GroupParticipant, GroupSession, now
from .security import digest
from .shield import Restrictions, check_dish, check_restaurant


class Seat(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    diet: Diet
    allergens: list[str] = Field(default_factory=list, max_length=30)
    budget: int = Field(gt=0, le=100_000)
    cuisine: str | None = None
    spice: int | None = Field(default=None, ge=0, le=5)

    @field_validator("cuisine")
    @classmethod
    def _known(cls, v: str | None) -> str | None:
        if v and v not in CUISINES:
            raise ValueError("unknown cuisine")
        return v or None


def eats(p: GroupParticipant) -> Restrictions:
    return Restrictions(frozenset({p.diet}), frozenset(p.allergens), f"{p.name}'s")


async def seat(db: AsyncSession, group_id: str, s: Seat, is_host: bool) -> tuple[GroupParticipant, str]:
    raw = "tgp_" + secrets.token_urlsafe(24)
    p = GroupParticipant(group_id=group_id, name=s.name, token_hash=digest(raw), is_host=is_host, diet=s.diet,
                         allergens=sorted(canonical_set(s.allergens)), budget_inr=s.budget, cuisine=s.cuisine,
                         spice=s.spice)
    db.add(p)
    await db.flush()
    return p, raw


async def create(db: AsyncSession, host: UserContext, name: str, me: Seat) -> dict[str, Any]:
    code = secrets.token_urlsafe(18)
    g = GroupSession(host_user_id=host.user_id, name=name, invite_hash=digest(code),
                     expires_at=now() + timedelta(minutes=settings.group_ttl_minutes))
    db.add(g)
    await db.flush()
    # The host's stored restrictions are used, whatever the form says.
    me = me.model_copy(update={"diet": host.diet, "allergens": sorted(host.allergens)})
    p, token = await seat(db, g.id, me, True)
    return {"group_id": g.id, "invite_code": code, "seat_token": token, "group": await view(db, g, p)}


async def join(db: AsyncSession, code: str, s: Seat) -> dict[str, Any]:
    g = await db.scalar(select(GroupSession).where(GroupSession.invite_hash == digest(code)).with_for_update())
    if not g:
        raise DomainError("INVITE_INVALID", "That invitation link is not valid.", status=404)
    check_open(g)
    if (await db.scalar(select(func.count()).where(GroupParticipant.group_id == g.id)) or 0) >= 12:
        raise DomainError("GROUP_FULL", "This table is full (12 people).", status=409)
    p, token = await seat(db, g.id, s, False)
    g.revision += 1
    return {"group_id": g.id, "seat_token": token, "group": await view(db, g, p)}


def check_open(g: GroupSession) -> None:
    if g.status != "open":
        raise DomainError("GROUP_CLOSED", "This group has already ordered.", status=409)
    if g.expires_at <= now():
        raise DomainError("GROUP_EXPIRED", "This group session has expired.", status=410)


async def enter(db: AsyncSession, group_id: str, token: str | None, *, write: bool = False,
                host: bool = False) -> tuple[GroupSession, GroupParticipant]:
    """Resolve a seat token. Membership is proven by the token; the group id alone gives nothing."""
    p = await db.scalar(select(GroupParticipant).where(GroupParticipant.token_hash == digest(token or ""),
                                                       GroupParticipant.group_id == group_id))
    if not p:
        raise DomainError("NOT_IN_GROUP", "Join this group with its invitation link first.", status=403)
    stmt = select(GroupSession).where(GroupSession.id == group_id)
    g = (await db.scalars(stmt.with_for_update().execution_options(populate_existing=True) if write else stmt)).one()
    if write:
        check_open(g)
    if host and not p.is_host:
        raise DomainError("HOST_ONLY", "Only the host can do that.", status=403)
    return g, p


async def _state(db: AsyncSession, group_id: str) -> tuple[list[GroupParticipant], dict[str, dict[str, Any]]]:
    people = list((await db.scalars(select(GroupParticipant).where(GroupParticipant.group_id == group_id)
                                    .order_by(GroupParticipant.is_host.desc(), GroupParticipant.id))).all())
    rows = (await db.execute(select(GroupAllocation, Dish).join(Dish, Dish.id == GroupAllocation.dish_id)
                             .where(GroupAllocation.group_id == group_id)
                             .order_by(GroupAllocation.line_id, GroupAllocation.participant_id))).unique().all()
    lines: dict[str, dict[str, Any]] = {}
    for a, dish in rows:
        lines.setdefault(a.line_id, {"dish": dish, "quantity": a.quantity, "people": []})["people"].append(
            a.participant_id)
    return people, lines


def split(lines: dict[str, dict[str, Any]], people: list[GroupParticipant]) -> dict[str, int]:
    """Paise per person. The odd paise of a shared dish go to its first sharers, so shares always add up exactly."""
    owed = {p.id: 0 for p in people}
    for ln in lines.values():
        total, n = ln["dish"].price_inr * ln["quantity"] * 100, len(ln["people"])
        for i, pid in enumerate(ln["people"]):
            owed[pid] += total // n + (1 if i < total % n else 0)
    return owed


async def view(db: AsyncSession, g: GroupSession, me: GroupParticipant) -> dict[str, Any]:
    people, lines = await _state(db, g.id)
    owed = split(lines, people)
    ctx = await load_context(db, g.host_user_id)
    first = next(iter(lines.values()), None)
    return {
        "group_id": g.id, "name": g.name, "status": g.status if g.status != "open" or g.expires_at > now() else
        "expired", "revision": g.revision, "expires_at": g.expires_at.isoformat(timespec="seconds"), "city": ctx.city,
        "order_id": g.order_id, "restaurant_name": first["dish"].restaurant.name if first else None,
        "you": {"id": me.id, "is_host": me.is_host, "name": me.name, "diet": me.diet, "allergens": me.allergens,
                "budget_inr": me.budget_inr, "remaining_paise": me.budget_inr * 100 - owed[me.id]},
        "people": [{"id": p.id, "name": p.name, "is_host": p.is_host, "owes_paise": owed[p.id],
                    "ready": any(p.id in ln["people"] for ln in lines.values())} for p in people],
        "lines": [{"line_id": k, "quantity": ln["quantity"], "shared_by": ln["people"],
                   "line_total_inr": ln["dish"].price_inr * ln["quantity"], "dish": dish_view(ln["dish"])}
                  for k, ln in lines.items()],
        "total_inr": sum(ln["dish"].price_inr * ln["quantity"] for ln in lines.values())}


async def _sync_cart(db: AsyncSession, g: GroupSession) -> None:
    """The group's cart mirrors its allocations, so preview, confirmation and placement are the ordinary ones."""
    cart = await lock_cart(db, g.host_user_id, g.id)
    _, lines = await _state(db, g.id)
    totals: dict[str, int] = {}
    for ln in lines.values():
        totals[ln["dish"].id] = totals.get(ln["dish"].id, 0) + ln["quantity"]
    if any(q > settings.max_quantity_per_item for q in totals.values()):
        raise DomainError("INVALID_QUANTITY", "That is more of one dish than an order can hold.", status=422)
    await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    db.add_all([CartItem(cart_id=cart.id, dish_id=d, quantity=q) for d, q in totals.items()])
    await touch(db, cart)
    g.revision += 1


async def add_line(db: AsyncSession, g: GroupSession, me: GroupParticipant, dish_id: str, quantity: int,
                   shared_with: list[str]) -> None:
    if not 1 <= quantity <= 20:
        raise DomainError("INVALID_QUANTITY", "Quantity must be 1 to 20.", status=422)
    people, lines = await _state(db, g.id)
    by_id = {p.id: p for p in people}
    ids = list(dict.fromkeys(shared_with or [me.id]))
    if any(i not in by_id for i in ids):
        raise DomainError("NOT_IN_GROUP", "Someone on that dish is not at this table.", status=422)
    if me.id not in ids and not me.is_host:
        raise DomainError("HOST_ONLY", "You can add dishes for yourself, alone or shared.", status=403)
    dish = await get_dish(db, dish_id)
    ctx = await load_context(db, g.host_user_id)
    if bad := check_restaurant(dish.restaurant, ctx.city):
        raise DomainError(bad[0].code, bad[0].message, status=422)
    if lines and next(iter(lines.values()))["dish"].restaurant_id != dish.restaurant_id:
        raise DomainError("RESTAURANT_CONFLICT", "The table is ordering from another restaurant already.", status=409)
    if mine := (check_dish(dish, eats(me)) if me.id in ids else []):
        raise DomainError(mine[0].code, mine[0].message, status=422)
    if any(check_dish(dish, eats(by_id[i])) for i in ids):
        raise DomainError("SHARED_RESTRICTION", f"Not everyone sharing {dish.name} can eat it.", status=422)
    line_id = secrets.token_hex(6)
    lines[line_id] = {"dish": dish, "quantity": quantity, "people": ids}
    owed = split(lines, people)
    over = [i for i in ids if owed[i] > by_id[i].budget_inr * 100]
    if over:
        raise DomainError("PARTICIPANT_BUDGET", "That is over your budget." if over == [me.id] else
                          "That would take someone over their budget.", status=422)
    db.add_all([GroupAllocation(line_id=line_id, participant_id=i, group_id=g.id, dish_id=dish.id, quantity=quantity)
                for i in ids])
    await db.flush()
    await _sync_cart(db, g)


async def remove_line(db: AsyncSession, g: GroupSession, me: GroupParticipant, line_id: str) -> None:
    _, lines = await _state(db, g.id)
    if line_id not in lines or not (me.is_host or me.id in lines[line_id]["people"]):
        raise DomainError("NOT_FOUND", "That dish is not yours to remove.", status=404)
    await db.execute(delete(GroupAllocation).where(GroupAllocation.line_id == line_id,
                                                   GroupAllocation.group_id == g.id))
    await _sync_cart(db, g)


async def leave(db: AsyncSession, g: GroupSession, me: GroupParticipant) -> None:
    """A guest takes their own dishes with them; dishes they shared stay for the others, who are re-billed. The host
    leaving closes the table. Either way the cart changes, so an approval already given no longer counts."""
    if me.is_host:
        g.expires_at = now()
        g.revision += 1
        return
    await db.execute(delete(GroupAllocation).where(GroupAllocation.participant_id == me.id))
    await db.delete(me)
    await db.flush()
    await _sync_cart(db, g)


def _fit(p: GroupParticipant, o: Offer) -> int:
    """How well one dish suits one person, 0-100."""
    spice = 1 - abs(o.dish.spice_level - p.spice) / 5 if p.spice is not None else 0.6
    return round(100 * (0.4 * (o.dish.rating - 3) / 2 + 0.25 * spice + 0.25 * (o.dish.restaurant.cuisine == p.cuisine)
                        + 0.1 * (1 - min(1, o.dish.price_inr / (p.budget_inr or 1)))))


async def optimize(db: AsyncSession, g: GroupSession, share: bool) -> dict[str, Any]:
    """One dish each, plus one dish for the table if it suits everyone, from the single best kitchen (CP-SAT).

    Maximises total fit plus three times the worst-off person's fit, so nobody is sacrificed for the average.
    Three terms make the answer a meal: a dessert counts as someone's main only if they asked for desserts, different
    plates are worth a little, and the shared dish is never one that somebody already has.
    """
    people, _ = await _state(db, g.id)
    offers = await city_offers(db, await load_context(db, g.host_user_id))
    m, n = cp_model.CpModel(), len(people)
    at = {r: m.new_bool_var(r) for r in sorted({o.dish.restaurant_id for o in offers})}
    m.add_exactly_one(at.values())
    own: list[tuple[int, Offer, Any]] = []
    for i, p in enumerate(people):
        for o in offers:
            if o.dish.price_inr <= p.budget_inr and not check_dish(o.dish, eats(p)):
                v = m.new_bool_var(f"{i}:{o.dish.id}")
                own.append((i, o, v))
                m.add_implication(v, at[o.dish.restaurant_id])
        mine = [v for j, _, v in own if j == i]
        if not mine:
            raise DomainError("GROUP_INFEASIBLE", "Someone at the table has no dish within their limits.", status=422)
        m.add_exactly_one(mine)
    table = [(o, m.new_bool_var(f"t:{o.dish.id}")) for o in offers
             if share and n > 1 and not any(check_dish(o.dish, eats(p)) for p in people)]
    for o, v in table:
        m.add_implication(v, at[o.dish.restaurant_id])
    m.add_at_most_one(v for _, v in table)
    family = {o.dish.id: o.dish.name.split(" (")[0] for o in offers}  # "Dal Khichdi (Large)" is still Dal Khichdi
    variety = []
    for f in sorted({family[o.dish.id] for _, o, _ in own}):
        mine = [v for _, o, v in own if family[o.dish.id] == f]
        shared = [v for o, v in table if family[o.dish.id] == f]
        used = m.new_bool_var(f"f:{f}")
        m.add(used <= sum(mine))
        variety.append(used)
        if shared:
            anyone = m.new_bool_var(f"a:{f}")
            m.add_max_equality(anyone, mine)
            m.add(sum(shared) + anyone <= 1)
    suits = {(i, o.dish.id): max(0, _fit(people[i], o) - (
        45 if o.dish.restaurant.cuisine == "Desserts" and people[i].cuisine != "Desserts" else 0)) for i, o, _ in own}
    # Shares are rounded up to a paisa each, so the real split can only be lower.
    shared_cost = sum(v * -(-o.dish.price_inr * 100 // n) for o, v in table)
    for i, p in enumerate(people):
        m.add(sum(v * o.dish.price_inr * 100 for j, o, v in own if j == i) + shared_cost <= p.budget_inr * 100)
    worst = m.new_int_var(0, 100, "worst")
    for i in range(n):
        m.add(worst <= sum(v * suits[i, o.dish.id] for j, o, v in own if j == i))
    m.maximize(sum(v * suits[i, o.dish.id] for i, o, v in own) + 3 * worst + 8 * sum(variety)
               + sum(v * (20 + round(10 * o.dish.rating)) for o, v in table))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 3
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 7
    status = solver.solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise DomainError("GROUP_INFEASIBLE", "No single kitchen can feed everyone within their budgets and rules.",
                          status=422)
    await db.execute(delete(GroupAllocation).where(GroupAllocation.group_id == g.id))
    for i, o, v in own:
        if solver.value(v):
            db.add(GroupAllocation(line_id=secrets.token_hex(6), participant_id=people[i].id, group_id=g.id,
                                   dish_id=o.dish.id, quantity=1))
    for o, v in table:
        if solver.value(v):
            line = secrets.token_hex(6)
            db.add_all([GroupAllocation(line_id=line, participant_id=p.id, group_id=g.id, dish_id=o.dish.id,
                                        quantity=1) for p in people])
    await db.flush()
    await _sync_cart(db, g)
    return {"proven_optimal": status == cp_model.OPTIMAL, "fairness_floor": solver.value(worst),
            "solve_ms": round(solver.wall_time * 1000)}


async def preview(db: AsyncSession, g: GroupSession) -> dict[str, Any]:
    people, lines = await _state(db, g.id)
    owed = split(lines, people)
    if any(owed[p.id] > p.budget_inr * 100 for p in people):
        raise DomainError("PARTICIPANT_BUDGET", "Someone is over their budget.", status=422)
    return await orders.preview(db, await load_context(db, g.host_user_id), g.id)


async def choices(db: AsyncSession, g: GroupSession, me: GroupParticipant) -> list[dict[str, Any]]:
    people, lines = await _state(db, g.id)
    left = me.budget_inr - split(lines, people)[me.id] / 100
    kitchen = next(iter(lines.values()))["dish"].restaurant_id if lines else None
    pool = [o for o in await city_offers(db, await load_context(db, g.host_user_id))
            if (kitchen is None or o.dish.restaurant_id == kitchen) and o.dish.price_inr <= left
            and not check_dish(o.dish, eats(me))]
    pool.sort(key=lambda o: (-_fit(me, o), o.dish.id))
    return [dish_view(o.dish, None, o.eta) | {"fit": _fit(me, o)} for o in pool[:30]]
