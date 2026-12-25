"""Cart mutations. Each one locks the cart row, enforces the Shield, bumps the version and voids open confirmations."""

from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .accounts import Diet, UserContext
from .allergens import canonical_set
from .catalog import dish_view, get_dish
from .config import settings
from .errors import DomainError
from .models import Cart, CartItem, Confirmation, GroupAllocation, GroupParticipant, now
from .shield import Line, Restrictions, Violation, assess, check_dish, check_restaurant, restrictions_of


def reject(violations: list[Violation]) -> DomainError:
    first = violations[0]
    return DomainError(first.code, first.message, status=422, violations=[v.as_dict() for v in violations])


async def lock_cart(db: AsyncSession, user_id: str, group_id: str | None = None) -> Cart:
    await db.execute(insert(Cart).values(user_id=user_id, group_id=group_id, version=1, constraints={})
                     .on_conflict_do_nothing())
    cond = Cart.group_id.is_(None) if group_id is None else Cart.group_id == group_id
    return (await db.scalars(select(Cart).where(Cart.user_id == user_id, cond).with_for_update()
                             .execution_options(populate_existing=True))).one()


async def cart_items(db: AsyncSession, cart_id: str) -> list[CartItem]:
    return list((await db.scalars(select(CartItem).where(CartItem.cart_id == cart_id)
                                  .order_by(CartItem.added_at, CartItem.dish_id)
                                  .execution_options(populate_existing=True))).unique().all())


async def cart_lines(db: AsyncSession, ctx: UserContext, cart: Cart, items: list[CartItem]) -> list[Line]:
    if cart.group_id is None:
        mine = [restrictions_of(ctx, cart.constraints)]
        return [Line(i.dish, i.quantity, mine) for i in items]
    rows = (await db.execute(select(GroupAllocation.dish_id, GroupParticipant)
                             .join(GroupParticipant, GroupParticipant.id == GroupAllocation.participant_id)
                             .where(GroupAllocation.group_id == cart.group_id))).all()
    eaters: dict[str, list[Restrictions]] = {}
    for dish_id, p in rows:
        eaters.setdefault(dish_id, []).append(Restrictions(frozenset({p.diet}), frozenset(p.allergens), f"{p.name}'s"))
    # A dish nobody claims falls back to the host's own restrictions instead of going unchecked.
    return [Line(i.dish, i.quantity, eaters.get(i.dish_id) or [restrictions_of(ctx)]) for i in items]


async def touch(db: AsyncSession, cart: Cart) -> None:
    cart.version += 1
    cart.updated_at = now()
    await db.execute(update(Confirmation).where(Confirmation.cart_id == cart.id, Confirmation.consumed_at.is_(None),
                                                Confirmation.invalidated_at.is_(None)).values(invalidated_at=now()))
    await db.flush()


async def view(db: AsyncSession, ctx: UserContext, cart: Cart | None = None) -> dict[str, Any]:
    if cart is None:
        cart = (await db.scalars(select(Cart).where(Cart.user_id == ctx.user_id, Cart.group_id.is_(None)))).first()
    if cart is None:
        return {"cart_id": None, "version": 0, "items": [], "item_count": 0, "total_inr": 0, "restaurant_id": None,
                "restaurant_name": None, "eta_minutes": None, "budget_inr": ctx.budget_inr,
                "remaining_budget_inr": ctx.budget_inr, "limits": {}, "is_valid": False, "problems": [],
                "warnings": []}
    items = await cart_items(db, cart.id)
    lines = await cart_lines(db, ctx, cart, items)
    a = assess(ctx, lines, cart.constraints, ctx.budget_inr)
    caps = [x for x in (ctx.budget_inr, cart.constraints.get("max_total")) if x]
    rest = items[0].dish.restaurant if items else None
    return {"cart_id": cart.id, "version": cart.version,
            "items": [dish_view(i.dish, None, i.dish.prep_minutes + a.travel_minutes) |
                      {"quantity": i.quantity, "line_total_inr": i.quantity * i.dish.price_inr} for i in items],
            "item_count": sum(i.quantity for i in items), "total_inr": a.total_inr,
            "restaurant_id": rest.id if rest else None, "restaurant_name": rest.name if rest else None,
            "eta_minutes": a.eta_minutes if items else None, "budget_inr": ctx.budget_inr,
            "remaining_budget_inr": min(caps) - a.total_inr if caps else None, "limits": cart.constraints,
            "is_valid": bool(items) and not a.violations, "problems": [v.as_dict() for v in a.violations],
            "warnings": a.warnings + ([e["message"] for e in a.extra_approval] if items else [])}


def check_quantity(quantity: int) -> None:
    if not 1 <= quantity <= settings.max_quantity_per_item:
        raise DomainError("INVALID_QUANTITY", f"Quantity must be between 1 and {settings.max_quantity_per_item}.",
                          status=422)


async def add(db: AsyncSession, ctx: UserContext, dish_id: str, quantity: int = 1,
              replace_cart: bool = False) -> dict[str, Any]:
    check_quantity(quantity)
    dish = await get_dish(db, dish_id)
    cart = await lock_cart(db, ctx.user_id)
    violations = check_dish(dish, restrictions_of(ctx, cart.constraints)) + check_restaurant(dish.restaurant, ctx.city)
    if violations:
        raise reject(violations)
    items = await cart_items(db, cart.id)
    if items and items[0].dish.restaurant_id != dish.restaurant_id:
        if not replace_cart:
            raise DomainError("RESTAURANT_CONFLICT", f"Your cart has items from {items[0].dish.restaurant.name}. One "
                              "order can only come from one restaurant. Pass replace_cart=true to start over.",
                              status=409, current_restaurant_id=items[0].dish.restaurant_id)
    if replace_cart:
        await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        items = []
    existing = next((i.quantity for i in items if i.dish_id == dish.id), 0)
    check_quantity(existing + quantity)
    await db.execute(insert(CartItem).values(cart_id=cart.id, dish_id=dish.id, quantity=quantity, added_at=now())
                     .on_conflict_do_update(index_elements=["cart_id", "dish_id"],
                                            set_={"quantity": existing + quantity}))
    await touch(db, cart)
    return await view(db, ctx, cart)


async def set_quantity(db: AsyncSession, ctx: UserContext, dish_id: str, quantity: int) -> dict[str, Any]:
    """Quantity 0 removes the line."""
    if quantity != 0:
        check_quantity(quantity)
    dish_id = dish_id.strip().upper()
    cart = await lock_cart(db, ctx.user_id)
    item = await db.get(CartItem, (cart.id, dish_id))
    if not item:
        raise DomainError("NOT_IN_CART", f"{dish_id[:20]} is not in your cart.", status=404)
    if quantity == 0:
        await db.delete(item)
    else:
        violations = check_dish(item.dish, restrictions_of(ctx, cart.constraints)) + \
            check_restaurant(item.dish.restaurant, ctx.city)
        if violations:
            raise reject(violations)
        item.quantity = quantity
    await db.flush()
    await touch(db, cart)
    return await view(db, ctx, cart)


async def clear(db: AsyncSession, ctx: UserContext) -> dict[str, Any]:
    cart = await lock_cart(db, ctx.user_id)
    await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    await touch(db, cart)
    return await view(db, ctx, cart)


async def limits_of(db: AsyncSession, ctx: UserContext) -> dict[str, Any]:
    """The explicit limits of the current order. Every surface that shows dishes applies them, not only the cart."""
    found = await db.scalar(select(Cart.constraints).where(Cart.user_id == ctx.user_id, Cart.group_id.is_(None)))
    return found or {}


async def set_limits(db: AsyncSession, ctx: UserContext, *, max_total: int | None, max_eta_minutes: int | None,
                     exclude_allergens: list[str], diet: Diet | None) -> dict[str, Any]:
    """Replace the explicit limits for this order. They add to the profile restrictions and cannot loosen them."""
    limits: dict[str, Any] = {}
    if max_total is not None:
        limits["max_total"] = max_total
    if max_eta_minutes is not None:
        limits["max_eta_minutes"] = max_eta_minutes
    if exclude_allergens:
        limits["exclude_allergens"] = sorted(canonical_set(exclude_allergens))
    if diet:
        limits["diet"] = diet
    cart = await lock_cart(db, ctx.user_id)
    if limits != cart.constraints:
        cart.constraints = limits
        await touch(db, cart)
    return await view(db, ctx, cart)
