"""Users and the authenticated context every domain function receives. No function takes a bare user id from a client."""

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .allergens import DATASET_ALLERGENS, canonical_set
from .errors import DomainError
from .models import Address, Allergen, Restaurant, User, UserAllergen, UserProfile

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
_DIET_ALIASES = {"vegetarian": "veg", "non-veg": "nonveg", "non_veg": "nonveg", "non-vegetarian": "nonveg",
                 "nonvegetarian": "nonveg", "egg": "eggetarian", "eggitarian": "eggetarian"}


class ProfileIn(BaseModel):
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=30)
    city: str = "Bengaluru"
    budget: int | None = Field(default=None, gt=0, le=1_000_000, description="Default budget per order, in rupees")
    address: str | None = Field(default=None, max_length=200)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("diet", mode="before")
    @classmethod
    def _diet(cls, v: Any) -> Any:
        v = v.strip().lower() if isinstance(v, str) else v
        return _DIET_ALIASES.get(v, v) if isinstance(v, str) else v

    @field_validator("allergens", mode="before")
    @classmethod
    def _allergens(cls, v: Any) -> Any:
        return [] if v is None else [v] if isinstance(v, str) else v


@dataclass(frozen=True)
class UserContext:
    user_id: str
    kind: str
    name: str
    diet: str
    allergens: frozenset[str]
    budget_inr: int | None
    city: str
    lat: float
    lng: float
    address_line: str
    coords_source: str

    def public(self) -> dict[str, Any]:
        return {"name": self.name, "kind": self.kind, "diet": self.diet, "allergens": sorted(self.allergens),
                "budget_inr": self.budget_inr, "city": self.city, "address": self.address_line,
                "coords_source": self.coords_source}


async def city_centroid(db: AsyncSession, city: str) -> tuple[str, float, float]:
    """Default location when the caller gives none: the mean position of that city's restaurants."""
    row = (await db.execute(select(func.min(Restaurant.city), func.avg(Restaurant.lat), func.avg(Restaurant.lng))
                            .where(func.lower(Restaurant.city) == city.strip().lower()))).one()
    if row[0] is None:
        cities = sorted((await db.scalars(select(Restaurant.city).distinct())).all())
        raise DomainError("CITY_NOT_SERVICEABLE", f"We do not deliver in '{city[:40]}'.", status=422, cities=cities)
    return row[0], round(float(row[1]), 6), round(float(row[2]), 6)


async def write_profile(db: AsyncSession, user_id: str, p: ProfileIn) -> None:
    city, lat, lng = await city_centroid(db, p.city)
    source = "city_centroid"
    if p.lat is not None and p.lng is not None:
        lat, lng, source = p.lat, p.lng, "user"
    await db.execute(insert(UserProfile).values(user_id=user_id, diet=p.diet, budget_inr=p.budget)
                     .on_conflict_do_update(index_elements=["user_id"], set_={"diet": p.diet, "budget_inr": p.budget}))
    codes = canonical_set(p.allergens)
    await db.execute(delete(UserAllergen).where(UserAllergen.user_id == user_id))
    for code in sorted(codes):
        await db.execute(insert(Allergen).values(code=code, in_dataset=code in DATASET_ALLERGENS)
                         .on_conflict_do_nothing())
        db.add(UserAllergen(user_id=user_id, allergen=code))
    await db.execute(delete(Address).where(Address.user_id == user_id))
    db.add(Address(user_id=user_id, line=p.address or f"{city} city centre", city=city, lat=lat, lng=lng,
                   coords_source=source))
    await db.flush()


async def create_user(db: AsyncSession, profile: ProfileIn, *, kind: str, name: str = "Guest",
                      email: str | None = None, password_hash: str | None = None) -> User:
    user = User(kind=kind, display_name=name, email=email, password_hash=password_hash)
    db.add(user)
    await db.flush()
    await write_profile(db, user.id, profile)
    return user


async def load_context(db: AsyncSession, user_id: str) -> UserContext:
    row = (await db.execute(
        select(User, UserProfile, Address).join(UserProfile, UserProfile.user_id == User.id)
        .join(Address, (Address.user_id == User.id) & Address.is_default).where(User.id == user_id))).first()
    if not row:
        raise DomainError("PROFILE_MISSING", "This account has no delivery profile yet.", status=409)
    user, prof, addr = row
    codes = (await db.scalars(select(UserAllergen.allergen).where(UserAllergen.user_id == user_id))).all()
    return UserContext(user.id, user.kind, user.display_name, prof.diet, frozenset(codes), prof.budget_inr, addr.city,
                       addr.lat, addr.lng, addr.line, addr.coords_source)
