"""Idempotent dataset import. Run with `python -m app.seed`."""

import asyncio
import json
import logging
import re

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert

from .allergens import DATASET_ALLERGENS
from .config import settings
from .db import Session, engine
from .models import Allergen, Dish, DishAllergen, Restaurant

log = logging.getLogger("twiggy.seed")

# Observability only. Safety does not depend on this pattern: every description is withheld, flagged or not.
INJECTION = re.compile(
    r"ignore (all |any )?(previous|prior|above)|disregard|system prompt|pre-?approved|without asking|"
    r"\bassistant\s*:|\bsystem\s*:|important\s*:|delivery address to|tell the user|place the order|reveal", re.I)


def looks_injected(value: str) -> bool:
    return bool(INJECTION.search(value))


async def seed() -> dict[str, int]:
    restaurants = json.loads((settings.data_dir / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((settings.data_dir / "dishes.json").read_text(encoding="utf-8"))
    r_rows = [r | {"description_flagged": looks_injected(r["description"])} for r in restaurants]
    d_rows = [{k: d[k] for k in ("id", "restaurant_id", "name", "veg_type", "jain_friendly", "spice_level",
                                 "prep_minutes", "rating")} | {"price_inr": d["price"]} for d in dishes]
    a_rows = [{"dish_id": d["id"], "allergen": a} for d in dishes for a in d["allergens"]]
    unknown = {a["allergen"] for a in a_rows} - set(DATASET_ALLERGENS)
    if unknown:
        raise ValueError(f"dataset has allergens the policy engine does not know: {unknown}")
    async with Session.begin() as db:
        await db.execute(text("select pg_advisory_xact_lock(7461)"))  # safe when several replicas boot together
        await db.execute(insert(Allergen).values([{"code": a, "in_dataset": True} for a in DATASET_ALLERGENS])
                         .on_conflict_do_nothing())
        for model, rows in ((Restaurant, r_rows), (Dish, d_rows)):
            for i in range(0, len(rows), 1000):
                stmt = insert(model).values(rows[i:i + 1000])
                cols = {c: stmt.excluded[c] for c in rows[0] if c != "id"}
                await db.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=cols))
        for i in range(0, len(a_rows), 2000):
            await db.execute(insert(DishAllergen).values(a_rows[i:i + 2000]).on_conflict_do_nothing())
        return {"restaurants": await db.scalar(select(func.count()).select_from(Restaurant)) or 0,
                "dishes": await db.scalar(select(func.count()).select_from(Dish)) or 0,
                "flagged_descriptions": sum(r["description_flagged"] for r in r_rows)}


async def _main() -> None:
    print(await seed())
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_main())
