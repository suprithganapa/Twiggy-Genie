"""Relational schema. Dataset ids (R001, D0001) are kept verbatim as primary keys; money is whole rupees."""

import secrets
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, MetaData, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def now() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str):
    return lambda: f"{prefix}_{secrets.token_hex(8)}"


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s", "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s", "pk": "pk_%(table_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"})
    type_annotation_map = {datetime: DateTime(timezone=True), dict[str, Any]: JSONB, list[Any]: JSONB}


def fk(target: str, **kw: Any):
    return mapped_column(ForeignKey(target, ondelete="CASCADE"), **kw)


# ---- identity -------------------------------------------------------------------------------

class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id("usr"))
    email: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    display_name: Mapped[str] = mapped_column(default="Guest")
    kind: Mapped[str] = mapped_column(default="standard")  # standard | guest | eval | playground
    created_at: Mapped[datetime] = mapped_column(default=now)
    __table_args__ = (CheckConstraint("kind in ('standard','guest','eval','playground')", name="kind"),)


class UserProfile(Base):
    __tablename__ = "user_profiles"
    user_id: Mapped[str] = fk("users.id", primary_key=True)
    diet: Mapped[str]
    budget_inr: Mapped[int | None]
    __table_args__ = (CheckConstraint("diet in ('veg','jain','eggetarian','nonveg')", name="diet"),
                      CheckConstraint("budget_inr > 0", name="budget"))


class Allergen(Base):
    __tablename__ = "allergens"
    code: Mapped[str] = mapped_column(primary_key=True)
    in_dataset: Mapped[bool]  # False: the menus carry no information about it, so it is never "verified"


class UserAllergen(Base):
    __tablename__ = "user_allergens"
    user_id: Mapped[str] = fk("users.id", primary_key=True)
    allergen: Mapped[str] = mapped_column(ForeignKey("allergens.code"), primary_key=True)


class Address(Base):
    __tablename__ = "addresses"
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id("adr"))
    user_id: Mapped[str] = fk("users.id", index=True)
    line: Mapped[str]
    city: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    coords_source: Mapped[str]  # user | city_centroid
    is_default: Mapped[bool] = mapped_column(default=True)


class AccessToken(Base):
    __tablename__ = "access_tokens"
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str] = fk("users.id", index=True)
    scope: Mapped[str]  # web | mcp | eval | agent
    created_at: Mapped[datetime] = mapped_column(default=now)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]


# ---- catalogue ------------------------------------------------------------------------------

class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str] = mapped_column(index=True)
    description: Mapped[str]  # UNTRUSTED. Never serialised to tools, prompts or agent state.
    description_flagged: Mapped[bool]
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int]
    dishes: Mapped[list["Dish"]] = relationship(back_populates="restaurant")


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    price_inr: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]
    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes", lazy="joined")
    allergen_rows: Mapped[list["DishAllergen"]] = relationship(lazy="selectin")
    __table_args__ = (CheckConstraint("price_inr > 0", name="price"),
                      CheckConstraint("spice_level between 0 and 5", name="spice"),
                      CheckConstraint("veg_type in ('veg','egg','nonveg')", name="veg_type"))

    @property
    def allergens(self) -> frozenset[str]:
        return frozenset(a.allergen for a in self.allergen_rows)


class DishAllergen(Base):
    __tablename__ = "dish_allergens"
    dish_id: Mapped[str] = fk("dishes.id", primary_key=True)
    allergen: Mapped[str] = mapped_column(ForeignKey("allergens.code"), primary_key=True, index=True)


# ---- transactions ---------------------------------------------------------------------------

class Cart(Base):
    """`version` increments on every mutation; confirmations are bound to it."""
    __tablename__ = "carts"
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id("crt"))
    user_id: Mapped[str] = fk("users.id")
    group_id: Mapped[str | None] = fk("group_sessions.id")
    version: Mapped[int] = mapped_column(default=1)
    # Explicit limits for this order: max_total, max_eta_minutes, exclude_allergens, diet.
    constraints: Mapped[dict[str, Any]] = mapped_column(default=dict)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)
    __table_args__ = (UniqueConstraint("user_id", "group_id", postgresql_nulls_not_distinct=True),)


class CartItem(Base):
    __tablename__ = "cart_items"
    cart_id: Mapped[str] = fk("carts.id", primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]
    added_at: Mapped[datetime] = mapped_column(default=now)
    dish: Mapped[Dish] = relationship(lazy="joined")
    __table_args__ = (CheckConstraint("quantity between 1 and 50", name="quantity"),)


class Confirmation(Base):
    __tablename__ = "confirmations"
    id_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str] = fk("users.id", index=True)
    cart_id: Mapped[str] = fk("carts.id", index=True)
    cart_version: Mapped[int]
    cart_hash: Mapped[str]
    total_inr: Mapped[int]
    stage: Mapped[int] = mapped_column(default=1)  # 2 = issued after the extra-approval step
    extra_approval_reasons: Mapped[list[Any]] = mapped_column(default=list)
    passport: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = mapped_column(default=now)
    expires_at: Mapped[datetime]
    consumed_at: Mapped[datetime | None]
    invalidated_at: Mapped[datetime | None]


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id("ord"))
    user_id: Mapped[str] = fk("users.id", index=True)
    group_id: Mapped[str | None] = mapped_column(ForeignKey("group_sessions.id", ondelete="SET NULL"))
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    # The unique key makes "one confirmation, one order" a database invariant, not just application logic.
    confirmation_hash: Mapped[str] = mapped_column(ForeignKey("confirmations.id_hash"), unique=True)
    status: Mapped[str] = mapped_column(default="PLACED")
    total_inr: Mapped[int]
    eta_minutes: Mapped[int]
    prep_minutes: Mapped[int]
    travel_minutes: Mapped[int]
    delivery_address: Mapped[dict[str, Any]]
    passport: Mapped[dict[str, Any]]
    placed_at: Mapped[datetime] = mapped_column(default=now)
    next_transition_at: Mapped[datetime | None]
    restaurant: Mapped[Restaurant] = relationship(lazy="joined")
    items: Mapped[list["OrderItem"]] = relationship(lazy="selectin")
    events: Mapped[list["OrderStatusEvent"]] = relationship(lazy="selectin", order_by="OrderStatusEvent.id")
    __table_args__ = (
        CheckConstraint("status in ('PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED','CANCELLED')",
                        name="status"),
        Index("ix_orders_due", "next_transition_at", postgresql_where="next_transition_at is not null"))


class OrderItem(Base):
    __tablename__ = "order_items"
    order_id: Mapped[str] = fk("orders.id", primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    name: Mapped[str]
    unit_price_inr: Mapped[int]
    quantity: Mapped[int]


class OrderStatusEvent(Base):
    __tablename__ = "order_status_events"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    order_id: Mapped[str] = fk("orders.id")
    status: Mapped[str]
    at: Mapped[datetime] = mapped_column(default=now)
    __table_args__ = (UniqueConstraint("order_id", "status"),)


# ---- conversation and memory ----------------------------------------------------------------

class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id("cnv"))
    user_id: Mapped[str] = fk("users.id", index=True)
    title: Mapped[str] = mapped_column(default="New craving")
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


class ConversationState(Base):
    __tablename__ = "conversation_states"
    conversation_id: Mapped[str] = fk("conversations.id", primary_key=True)
    state: Mapped[dict[str, Any]] = mapped_column(default=dict)


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = fk("conversations.id", index=True)
    role: Mapped[str]
    text: Mapped[str]
    components: Mapped[list[Any]] = mapped_column(default=list)
    at: Mapped[datetime] = mapped_column(default=now)


class Preference(Base):
    """Taste only. Allergies and diet live on the profile and are never inferred."""
    __tablename__ = "preferences"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[str] = fk("users.id", index=True)
    kind: Mapped[str]  # cuisine | dish | restaurant | spice
    value: Mapped[str]
    source: Mapped[str]  # explicit | forgotten (a tombstone that stops re-learning)
    __table_args__ = (UniqueConstraint("user_id", "kind", "value"),)


# ---- groups ---------------------------------------------------------------------------------

class GroupSession(Base):
    __tablename__ = "group_sessions"
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id("grp"))
    host_user_id: Mapped[str] = fk("users.id", index=True)
    name: Mapped[str]
    invite_hash: Mapped[str] = mapped_column(unique=True)
    status: Mapped[str] = mapped_column(default="open")  # open | ordered
    revision: Mapped[int] = mapped_column(default=1)
    order_id: Mapped[str | None]
    expires_at: Mapped[datetime]


class GroupParticipant(Base):
    __tablename__ = "group_participants"
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id("ppl"))
    group_id: Mapped[str] = fk("group_sessions.id", index=True)
    name: Mapped[str]
    token_hash: Mapped[str] = mapped_column(unique=True)
    is_host: Mapped[bool] = mapped_column(default=False)
    diet: Mapped[str]
    allergens: Mapped[list[Any]] = mapped_column(default=list)
    budget_inr: Mapped[int]
    cuisine: Mapped[str | None]
    spice: Mapped[int | None]


class GroupAllocation(Base):
    """One portion line; several participants on the same `line_id` share it."""
    __tablename__ = "group_allocations"
    line_id: Mapped[str] = mapped_column(primary_key=True)
    participant_id: Mapped[str] = fk("group_participants.id", primary_key=True)
    group_id: Mapped[str] = fk("group_sessions.id", index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int]


# ---- observability --------------------------------------------------------------------------

class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[str | None] = mapped_column(index=True)
    user_kind: Mapped[str] = mapped_column(default="standard")
    code: Mapped[str] = mapped_column(index=True)
    tool: Mapped[str | None]
    detail: Mapped[dict[str, Any]] = mapped_column(default=dict)
    at: Mapped[datetime] = mapped_column(default=now)


class ToolCall(Base):
    __tablename__ = "tool_calls"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tool: Mapped[str] = mapped_column(index=True)
    caller: Mapped[str]  # agent | external
    ok: Mapped[bool]
    error_code: Mapped[str | None]
    latency_ms: Mapped[float]
    at: Mapped[datetime] = mapped_column(default=now, index=True)


class AgentTurn(Base):
    __tablename__ = "agent_turns"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    intent: Mapped[str]
    understanding: Mapped[str]  # grammar | llm | grammar_fallback
    tool_calls: Mapped[int]
    latency_ms: Mapped[float]
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[float] = mapped_column(default=0.0)
    injection_suspected: Mapped[bool] = mapped_column(default=False)
    at: Mapped[datetime] = mapped_column(default=now)


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id("run"))
    created_at: Mapped[datetime] = mapped_column(default=now)
    summary: Mapped[dict[str, Any]]


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"
    run_id: Mapped[str] = fk("evaluation_runs.id", primary_key=True)
    case_id: Mapped[str] = mapped_column(primary_key=True)
    passed: Mapped[bool]
    result: Mapped[dict[str, Any]]
