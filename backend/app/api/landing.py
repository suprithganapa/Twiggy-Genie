"""What the landing page needs before anyone signs in: catalogue dishes to show, and the grammar's reading of a sentence.
Both are read-only, touch no account and never call a model, so nothing a stranger types costs money or leaves here."""

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..agent.nlu import is_unsure, parse
from ..models import Dish, Restaurant
from ..security import limiter
from .deps import Db, client_ip

router = APIRouter(prefix="/api", tags=["landing"])
SHOWN = ("query", "cuisine", "min_spice", "max_spice", "max_total", "max_eta_minutes", "exclude_allergens",
         "exclude_words", "diet", "quantity")


class Sentence(BaseModel):
    text: str = Field(max_length=600)


@router.get("/showcase")
async def showcase(request: Request, db: Db,
                   city: Annotated[str, Query(max_length=40)] = "Bengaluru") -> list[dict[str, Any]]:
    """For each dish name, the best-rated and the cheapest one in open kitchens of one city, best first."""
    limiter.check(f"showcase:{client_ip(request)}", 60)
    rows = await db.scalars(select(Dish).join(Restaurant).where(Restaurant.city == city, Restaurant.is_open)
                            .order_by(Dish.rating.desc(), Restaurant.rating.desc(), Dish.id))
    best: dict[str, Dish] = {}
    cheapest: dict[str, Dish] = {}
    for d in rows:
        name = d.name.partition(" (")[0]
        best.setdefault(name, d)
        if name not in cheapest or d.price_inr < cheapest[name].price_inr:
            cheapest[name] = d
    chosen = {d.id: d for d in (*best.values(), *cheapest.values())}.values()
    return [{"dish_id": d.id, "name": d.name, "restaurant_name": d.restaurant.name, "cuisine": d.restaurant.cuisine,
             "price_inr": d.price_inr, "rating": d.rating, "veg_type": d.veg_type, "spice_level": d.spice_level,
             "jain_friendly": d.jain_friendly, "allergens": sorted(d.allergens), "prep_minutes": d.prep_minutes}
            for d in sorted(chosen, key=lambda d: (-d.rating, d.id))]


@router.post("/read")
async def read(body: Sentence, request: Request) -> dict[str, Any]:
    """How the built-in grammar reads a sentence. The agent reads it again, with the model's help if it needs it."""
    limiter.check(f"read:{client_ip(request)}", 120)
    if not body.text.strip():
        return {"constraints": {}, "unsure": False}
    turn = parse(body.text)
    return {"constraints": turn.model_dump(include=set(SHOWN), exclude_defaults=True),
            "unsure": is_unsure(body.text, turn)}
