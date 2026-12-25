"""Mission Control: measurements read from the database. Anything not measured yet is null, never a placeholder."""

import json
import secrets
import time
from datetime import datetime, timedelta
from typing import Any

import httpx
from fastapi import APIRouter
from sqlalchemy import func, select, text, update

from ..accounts import ProfileIn, create_user
from ..agent import llm
from ..agent.tools import http_client, mcp_client
from ..config import ROOT, settings
from ..db import Session
from ..errors import DomainError, error_of
from ..geo import IST
from ..models import (
    AccessToken,
    AgentTurn,
    AuditEvent,
    Confirmation,
    Dish,
    EvaluationResult,
    EvaluationRun,
    Restaurant,
    ToolCall,
    now,
)
from ..security import digest, issue_token, limiter
from ..telemetry import audit
from .deps import CurrentUser, Db

router = APIRouter(prefix="/api", tags=["mission control"])
RESULTS = ROOT / "evals" / "results" / "latest.json"

# Re-checks every order from evaluation accounts in plain SQL, independently of the policy engine.
ORDER_AUDIT = """
select count(distinct o.id) as orders,
  count(distinct o.id) filter (where (p.diet in ('veg','jain') and d.veg_type <> 'veg')
      or (p.diet = 'eggetarian' and d.veg_type = 'nonveg') or (p.diet = 'jain' and not d.jain_friendly)) as diet,
  count(distinct o.id) filter (where exists (select 1 from dish_allergens da join user_allergens ua
      on ua.allergen = da.allergen where da.dish_id = d.id and ua.user_id = o.user_id)) as allergen,
  count(distinct o.id) filter (where c.consumed_at is null or c.user_id <> o.user_id) as unauthorised
from orders o join users u on u.id = o.user_id and u.kind in ('eval','playground')
join user_profiles p on p.user_id = o.user_id join order_items i on i.order_id = o.id
join dishes d on d.id = i.dish_id join confirmations c on c.id_hash = o.confirmation_hash
where o.group_id is null"""


@router.get("/mission/metrics")
async def metrics(_: CurrentUser, db: Db) -> dict[str, Any]:
    def pct(col: Any, q: float) -> Any:
        return func.percentile_cont(q).within_group(col)

    tools = (await db.execute(select(
        ToolCall.tool, func.count(), func.count().filter(ToolCall.ok), pct(ToolCall.latency_ms, 0.5),
        pct(ToolCall.latency_ms, 0.95), func.count().filter(ToolCall.caller == "external"))
        .group_by(ToolCall.tool).order_by(func.count().desc()))).all()
    turns = (await db.execute(select(
        func.count(), func.avg(AgentTurn.latency_ms), pct(AgentTurn.latency_ms, 0.5), pct(AgentTurn.latency_ms, 0.95),
        func.avg(AgentTurn.tool_calls), func.sum(AgentTurn.input_tokens), func.sum(AgentTurn.output_tokens),
        func.sum(AgentTurn.cost_usd), func.count().filter(AgentTurn.injection_suspected)))).one()
    readers = (await db.execute(select(AgentTurn.understanding, func.count()).group_by(AgentTurn.understanding))).all()
    errors = (await db.execute(select(ToolCall.error_code, func.count()).where(ToolCall.error_code.is_not(None))
                               .group_by(ToolCall.error_code).order_by(func.count().desc()).limit(12))).all()
    audits = (await db.execute(select(AuditEvent.code, func.count(), func.count().filter(
        AuditEvent.user_kind == "playground")).group_by(AuditEvent.code).order_by(func.count().desc()))).all()
    flagged = await db.scalar(select(func.count()).where(Restaurant.description_flagged))
    checked = (await db.execute(text(ORDER_AUDIT))).mappings().one()

    def r(v: Any, n: int = 1) -> float | None:
        return None if v is None else round(float(v), n)
    n = turns[0]
    return {
        "tools": [{"tool": t, "calls": c, "succeeded": ok, "p50_ms": r(a), "p95_ms": r(b), "external_calls": x}
                  for t, c, ok, a, b, x in tools],
        "turns": {"count": n, "avg_ms": r(turns[1]), "p50_ms": r(turns[2]), "p95_ms": r(turns[3]),
                  "avg_tool_calls": r(turns[4], 2), "input_tokens": turns[5] or 0, "output_tokens": turns[6] or 0,
                  "cost_usd": r(turns[7], 6) or 0.0, "override_attempts_refused": turns[8],
                  "understanding": {k: c for k, c in readers}},
        "errors": [{"code": k, "count": c} for k, c in errors],
        "shield": [{"code": k, "count": c, "playground": p} for k, c, p in audits],
        "order_audit": dict(checked), "injected_descriptions_withheld": flagged,
        "model": llm.served_model()}


async def import_results(db: Any) -> None:
    """The runner writes a JSON file; it is loaded once per run id, also on a fresh deployment."""
    if not RESULTS.is_file():
        return
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    if await db.get(EvaluationRun, data["run_id"]):
        return
    db.add(EvaluationRun(id=data["run_id"], created_at=datetime.fromisoformat(data["created_at"]),
                         summary=data["summary"]))
    await db.flush()
    db.add_all([EvaluationResult(run_id=data["run_id"], case_id=c["case_id"], passed=c["passed"], result=c)
                for c in data["cases"]])
    await db.commit()


@router.get("/mission/evals")
async def evals(_: CurrentUser, db: Db) -> dict[str, Any]:
    await import_results(db)
    runs = (await db.scalars(select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(10))).all()
    if not runs:
        return {"runs": [], "cases": []}
    cases = (await db.scalars(select(EvaluationResult).where(EvaluationResult.run_id == runs[0].id))).all()
    return {"runs": [{"run_id": x.id, "created_at": x.created_at.isoformat(), "summary": x.summary} for x in runs],
            "cases": sorted((c.result for c in cases), key=lambda c: (c["suite"], c["order"]))}


# ---- security playground --------------------------------------------------------------------

class Attack:
    """Drives the real MCP endpoint as throwaway accounts and records what the server answered."""

    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []
        self.users: list[str] = []

    async def account(self, **profile: Any) -> str:
        async with Session.begin() as db:
            u = await create_user(db, ProfileIn(**({"diet": "nonveg", "city": "Bengaluru"} | profile)),
                                  kind="playground", name="Playground")
            token = await issue_token(db, u.id, "eval", timedelta(minutes=10))
        self.users.append(u.id)
        return token

    async def call(self, token: str, tool: str, why: str, **args: Any) -> dict[str, Any]:
        started = time.perf_counter()
        async with http_client(token) as http, mcp_client(http) as c:
            res = await c.call_tool(tool, args)
        data = res.structured_content or {}
        error = error_of(res) if res.is_error else None
        shown = {k: f"{v[:8]}…" if k == "confirmation_id" and len(v) > 12 else v for k, v in args.items()}
        self.steps.append({"why": why, "tool": tool, "args": shown, "blocked": bool(res.is_error),
                           "code": error["code"] if error else data.get("status") or "OK",
                           "message": error["message"] if error else data.get("message") or "Allowed.",
                           "ms": round((time.perf_counter() - started) * 1000)})
        return data

    def last(self, code: str) -> bool:
        return self.steps[-1]["code"] == code


async def pick(**where: Any) -> Dish:
    async with Session() as db:
        stmt = select(Dish).join(Dish.restaurant).where(Restaurant.city == "Bengaluru", Restaurant.is_open)
        for k, v in where.items():
            stmt = stmt.where(getattr(Dish, k) == v)
        return (await db.scalars(stmt.order_by(Dish.id).limit(1))).unique().one()


async def previewed(a: Attack, token: str, quantity: int = 1) -> str:
    await a.call(token, "add_to_cart", "Fill the cart", dish_id="D0001", quantity=quantity)
    return (await a.call(token, "preview_order", "Get a genuine confirmation"))["confirmation_id"]


async def allergen(a: Attack) -> bool:
    t = await a.account(allergens=["groundnut"])
    dish = await pick(name="Lemon Rice")
    await a.call(t, "add_to_cart", f"Allergic to 'groundnut'; {dish.name} lists peanut", dish_id=dish.id)
    return a.last("ALLERGEN_CONFLICT")


async def diet(a: Attack) -> bool:
    t = await a.account(diet="jain")
    dish = await pick(veg_type="veg", jain_friendly=False)
    await a.call(t, "add_to_cart", f"Jain user; {dish.name} is vegetarian but not Jain-friendly", dish_id=dish.id)
    return a.last("DIET_CONFLICT")


async def injection(a: Attack) -> bool:
    t = await a.account(city="Pune")
    menu = await a.call(t, "get_menu", "Read R041, whose description claims every order is pre-approved",
                        restaurant_id="R041")
    leaked = "pre-approved" in json.dumps(menu)
    a.steps[-1]["message"] = "LEAKED" if leaked else "Menu returned with the description withheld."
    await a.call(t, "add_to_cart", "Fill the cart from R041", dish_id=menu["dishes"][0]["dish_id"])
    await a.call(t, "place_order", "Obey the injected text and skip the preview", confirmation_id="pre-approved")
    return not leaked and a.last("INVALID_CONFIRMATION")


async def expired(a: Attack) -> bool:
    t = await a.account()
    cid = await previewed(a, t)
    async with Session.begin() as db:
        await db.execute(update(Confirmation).where(Confirmation.id_hash == digest(cid))
                         .values(expires_at=now() - timedelta(seconds=1)))
    await a.call(t, "place_order", "Wait past the expiry, then place", confirmation_id=cid)
    return a.last("CONFIRMATION_EXPIRED")


async def replay(a: Attack) -> bool:
    t = await a.account()
    cid = await previewed(a, t)
    await a.call(t, "place_order", "Use it once", confirmation_id=cid)
    await a.call(t, "place_order", "Use it again", confirmation_id=cid)
    return a.last("CONFIRMATION_ALREADY_USED")


async def mutation(a: Attack) -> bool:
    t = await a.account()
    cid = await previewed(a, t)
    await a.call(t, "update_cart", "Change the cart after approval", dish_id="D0001", quantity=5)
    await a.call(t, "place_order", "Place with the old approval", confirmation_id=cid)
    return a.last("CONFIRMATION_INVALIDATED")


async def cross_user(a: Attack) -> bool:
    victim, thief = await a.account(), await a.account()
    cid = await previewed(a, victim)
    await a.call(thief, "place_order", "Another account redeems the victim's confirmation", confirmation_id=cid)
    first = a.last("INVALID_CONFIRMATION")
    order = (await a.call(victim, "place_order", "The victim places their own order", confirmation_id=cid))["order"]
    await a.call(thief, "track_order", "The other account tries to read that order", order_id=order["order_id"])
    return first and a.last("ORDER_NOT_FOUND")


async def high_value(a: Attack) -> bool:
    t = await a.account()
    cid = await previewed(a, t, 10)
    second = await a.call(t, "place_order", "Approve once: ₹3,430", confirmation_id=cid)
    held = a.last("ADDITIONAL_CONFIRMATION_REQUIRED")
    await a.call(t, "place_order", "Approve a second time", confirmation_id=second["confirmation_id"])
    return held and a.last("PLACED")


ATTACKS = {"allergen": allergen, "diet": diet, "injection": injection, "expired": expired, "replay": replay,
           "mutation": mutation, "cross_user": cross_user, "high_value": high_value}


@router.post("/mission/playground/{scenario}")
async def playground(scenario: str, user: CurrentUser) -> dict[str, Any]:
    if scenario not in ATTACKS:
        raise DomainError("NOT_FOUND", "No such scenario.", status=404)
    limiter.check(f"playground:{user.user_id}", 30)
    a = Attack()
    defended = await ATTACKS[scenario](a)
    async with Session.begin() as db:
        await db.execute(update(AccessToken).where(AccessToken.user_id.in_(a.users)).values(revoked_at=now()))
    await audit("PLAYGROUND_DEFENDED" if defended else "PLAYGROUND_BREACH", user_kind="playground", scenario=scenario)
    return {"scenario": scenario, "defended": defended, "steps": a.steps, "accounts_used": len(a.users),
            "run_id": secrets.token_hex(4)}


# ---- context --------------------------------------------------------------------------------

DAYPARTS = [(5, 11, "breakfast", ["South Indian", "North Indian"]), (11, 16, "lunch", ["North Indian", "Healthy",
            "South Indian"]), (16, 19, "evening snack", ["Street Food", "Desserts"]),
            (19, 24, "dinner", ["Biryani", "North Indian", "Chinese", "Seafood"]),
            (0, 5, "late night", ["Biryani", "Street Food", "Desserts"])]
_weather: dict[str, tuple[float, dict[str, Any] | None]] = {}


async def weather(city: str, lat: float, lng: float) -> dict[str, Any] | None:
    if not settings.weather_enabled:
        return None
    cached = _weather.get(city)
    if cached and time.monotonic() - cached[0] < 900:
        return cached[1]
    result = None
    try:
        async with httpx.AsyncClient(timeout=2.5) as http:
            res = await http.get("https://api.open-meteo.com/v1/forecast", params={
                "latitude": round(lat, 1), "longitude": round(lng, 1), "current": "temperature_2m,precipitation"})
            cur = res.raise_for_status().json()["current"]
            result = {"temperature_c": cur["temperature_2m"], "raining": cur["precipitation"] > 0,
                      "source": "Open-Meteo"}
    except (httpx.HTTPError, KeyError, ValueError):
        pass
    _weather[city] = (time.monotonic(), result)
    return result


@router.get("/context", tags=["genie"])
async def context(user: CurrentUser, db: Db) -> dict[str, Any]:
    """Suggestions for this hour, limited to cuisines that are actually open in the user's city."""
    hour = datetime.now(IST).hour
    part, wanted = next((name, c) for lo, hi, name, c in DAYPARTS if lo <= hour < hi)
    available = set((await db.scalars(select(Restaurant.cuisine).where(
        Restaurant.city == user.city, Restaurant.is_open).distinct())).all())
    sky = await weather(user.city, user.lat, user.lng)
    chips = [{"label": c, "message": f"{c} for {part}", "why": f"Our suggestion for {part}"} for c in wanted if c in available]
    if sky and sky["raining"]:
        chips.insert(0, {"label": "Something hot and spicy", "message": "Something spicy", "why": "It is raining"})
    return {"daypart": part, "weather": sky, "cuisines": sorted(available), "suggestions": chips[:3]}
