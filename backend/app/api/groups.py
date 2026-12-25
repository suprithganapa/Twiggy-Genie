import asyncio
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import groups, orders
from ..accounts import load_context
from ..db import Session
from ..errors import DomainError
from ..groups import Seat
from ..security import limiter
from ..telemetry import audit
from .deps import SSE_HEADERS, CurrentUser, Db, client_ip, sse

router = APIRouter(prefix="/api/groups", tags=["groups"])
SeatToken = Annotated[str | None, Header(alias="X-Seat-Token")]


class Create(BaseModel):
    name: str = Field(default="Our table", min_length=1, max_length=60)
    me: Seat


class Join(BaseModel):
    code: str = Field(max_length=60)
    me: Seat


class NewLine(BaseModel):
    dish_id: str = Field(max_length=20)
    quantity: int = 1
    shared_with: list[str] = Field(default_factory=list, max_length=12)


class Optimize(BaseModel):
    share_a_dish: bool = True


class Place(BaseModel):
    confirmation_id: str = Field(max_length=200)


@router.post("", status_code=201)
async def create(body: Create, user: CurrentUser, db: Db) -> dict[str, Any]:
    out = await groups.create(db, user, body.name, body.me)
    await db.commit()
    return out


@router.post("/join", status_code=201)
async def join(body: Join, request: Request, db: Db) -> dict[str, Any]:
    limiter.check(f"join:{client_ip(request)}", 30)
    out = await groups.join(db, body.code, body.me)
    await db.commit()
    return out


@router.get("/{group_id}")
async def show(group_id: str, db: Db, seat: SeatToken = None) -> dict[str, Any]:
    return await groups.view(db, *await groups.enter(db, group_id, seat))


@router.post("/{group_id}/lines")
async def add(group_id: str, body: NewLine, db: Db, seat: SeatToken = None) -> dict[str, Any]:
    g, me = await groups.enter(db, group_id, seat, write=True)
    await groups.add_line(db, g, me, body.dish_id, body.quantity, body.shared_with)
    await db.commit()
    return await groups.view(db, g, me)


@router.delete("/{group_id}/lines/{line_id}")
async def remove(group_id: str, line_id: str, db: Db, seat: SeatToken = None) -> dict[str, Any]:
    g, me = await groups.enter(db, group_id, seat, write=True)
    await groups.remove_line(db, g, me, line_id)
    await db.commit()
    return await groups.view(db, g, me)


@router.delete("/{group_id}/me", status_code=204)
async def leave(group_id: str, db: Db, seat: SeatToken = None) -> None:
    await groups.leave(db, *await groups.enter(db, group_id, seat, write=True))
    await db.commit()


@router.get("/{group_id}/menu")
async def menu(group_id: str, db: Db, seat: SeatToken = None) -> list[dict[str, Any]]:
    """Dishes this person can eat within their budget: from the table's kitchen, or the best of the city."""
    g, me = await groups.enter(db, group_id, seat)
    return await groups.choices(db, g, me)


@router.post("/{group_id}/optimize")
async def optimize(group_id: str, body: Optimize, db: Db, seat: SeatToken = None) -> dict[str, Any]:
    g, me = await groups.enter(db, group_id, seat, write=True, host=True)
    result = await groups.optimize(db, g, body.share_a_dish)
    await db.commit()
    return {"result": result, "group": await groups.view(db, g, me)}


@router.post("/{group_id}/preview")
async def preview(group_id: str, user: CurrentUser, db: Db, seat: SeatToken = None) -> dict[str, Any]:
    g, _ = await groups.enter(db, group_id, seat, write=True, host=True)
    if g.host_user_id != user.user_id:
        raise DomainError("HOST_ONLY", "Only the host can do that.", status=403)
    out = await groups.preview(db, g)
    await db.commit()
    return out


@router.post("/{group_id}/place")
async def place(group_id: str, body: Place, user: CurrentUser, db: Db, seat: SeatToken = None) -> dict[str, Any]:
    g, _ = await groups.enter(db, group_id, seat, write=True, host=True)
    if g.host_user_id != user.user_id:
        raise DomainError("HOST_ONLY", "Only the host can do that.", status=403)
    out = await orders.place(db, user, body.confirmation_id, group_id=g.id)
    await db.commit()
    await audit("ORDER_PLACED" if out["order_placed"] else "EXTRA_APPROVAL_REQUIRED", user_id=user.user_id,
                user_kind=user.kind, tool="group")
    return out


@router.get("/{group_id}/stream")
async def stream(group_id: str, request: Request, db: Db, seat: SeatToken = None) -> StreamingResponse:
    await groups.enter(db, group_id, seat)
    await db.commit()  # an open table must not keep a database connection

    async def events() -> AsyncIterator[str]:
        last: tuple[Any, ...] | None = None
        while not await request.is_disconnected():
            try:
                async with Session.begin() as s:
                    g, me = await groups.enter(s, group_id, seat)
                    data = await groups.view(s, g, me)
                    if g.order_id:
                        data["order"] = await orders.track(s, await load_context(s, g.host_user_id), g.order_id)
            except DomainError:  # this person left the table in another tab
                return
            mark = (data["revision"], data["status"], data.get("order", {}).get("status"))
            if mark != last:
                last = mark
                yield sse("group", data)
                if data["status"] == "expired" or data.get("order", {}).get("status") in ("DELIVERED", "CANCELLED"):
                    return
            else:
                yield ": keep-alive\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)
