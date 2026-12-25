"""One chat turn as a Server-Sent Event stream. Events leave as the work happens; nothing is replayed or faked."""

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from .. import carts, memory
from ..accounts import UserContext
from ..agent.graph import PERSISTED, Deps, genie
from ..agent.tools import Toolbox, http_client, mcp_client
from ..db import Session
from ..errors import DomainError
from ..models import Conversation, ConversationMessage, ConversationState
from ..security import issue_token, limiter, revoke_token
from ..telemetry import audit, record_turn
from .deps import SSE_HEADERS, CurrentUser, Db, sse

router = APIRouter(prefix="/api", tags=["genie"])
log = logging.getLogger("twiggy.chat")
_busy: set[str] = set()


class Action(BaseModel):
    """What a button does. A closed list: the interface cannot ask the agent for anything else."""
    type: Literal["approve", "accept", "choose", "add", "checkout", "track", "cancel"]
    index: int = Field(default=0, ge=0, le=20)
    dish_id: str | None = Field(default=None, max_length=20)
    replace: bool = False
    order_id: str | None = Field(default=None, max_length=40)
    passport_hash: str | None = Field(default=None, max_length=64)


class ChatIn(BaseModel):
    message: str = Field(default="", max_length=600)
    action: Action | None = None
    conversation_id: str | None = None
    source: Literal["text", "voice"] = "text"
    seen: list[str] = Field(default_factory=list, max_length=100)     # dish ids already on screen, for "show me more"

    @model_validator(mode="after")
    def _something(self) -> "ChatIn":
        if not self.message.strip() and not self.action:
            raise ValueError("Send a message or an action.")
        return self


async def open_conversation(user: UserContext, body: ChatIn) -> tuple[str, dict[str, Any]]:
    async with Session.begin() as db:
        if body.conversation_id:
            conv = await db.get(Conversation, body.conversation_id)
            if not conv or conv.user_id != user.user_id:
                raise DomainError("CONVERSATION_NOT_FOUND", "No such conversation.", status=404)
        else:
            conv = Conversation(user_id=user.user_id, title=body.message.strip()[:60] or "New craving")
            db.add(conv)
            await db.flush()
            db.add(ConversationState(conversation_id=conv.id, state={}))
        state = await db.get(ConversationState, conv.id)
        if body.message.strip():
            db.add(ConversationMessage(conversation_id=conv.id, role="user", text=body.message.strip()))
        return conv.id, inherit(dict(state.state) if state else {}, await carts.view(db, user))


def inherit(state: dict[str, Any], cart: dict[str, Any]) -> dict[str, Any]:
    """Limits belong to the order, not to the chat that set them. While its cart has items, every conversation (a new
    one, or one that an external MCP client worked beside) starts from them, so nothing is relaxed by switching."""
    if not cart["items"]:
        return state
    mine, theirs = state.get("limits"), cart["limits"]
    if not mine:
        return state | {"limits": dict(theirs), "inherited": True}
    limits = {k: v for k, v in theirs.items() if k == "diet"} | mine
    if avoid := {*mine.get("exclude_allergens", []), *theirs.get("exclude_allergens", [])}:
        limits["exclude_allergens"] = sorted(avoid)
    return state | {"limits": limits}


async def run_turn(user: UserContext, body: ChatIn, conv_id: str, state: dict[str, Any],
                   queue: "asyncio.Queue[tuple[str, dict[str, Any]] | None]") -> None:
    started, components, token = time.perf_counter(), [], ""

    def emit(event: str, data: dict[str, Any]) -> None:
        if event == "component":
            components.append(data)
        queue.put_nowait((event, data))

    async def past() -> Any:
        async with Session() as db:
            return await memory.usual(db, user)

    deps = toolbox = None
    try:
        async with Session.begin() as db:
            token = await issue_token(db, user.user_id, "agent", timedelta(minutes=5))
        async with http_client(token) as http, mcp_client(http) as client:
            toolbox = Toolbox(client, emit)
            deps = Deps(user, toolbox, emit, past, body.source, body.action.model_dump() if body.action else None,
                    seen=body.seen)
            out = await genie.ainvoke({**state, "text": body.message}, context=deps)
        async with Session.begin() as db:
            row = await db.get(ConversationState, conv_id)
            if row:
                row.state = {k: out.get(k) for k in PERSISTED}
            db.add(ConversationMessage(conversation_id=conv_id, role="genie", text=" ".join(deps.said),
                                       components=components))
        async with Session() as db:
            cart = await carts.view(db, user)
        emit("state", {"cart": cart, "limits": out.get("limits") or {}, "craving": {
            k: v for k, v in (out.get("craving") or {}).items() if v and k in
            ("query", "cuisine", "min_spice", "max_spice", "occasion", "goals", "exclude_cuisines") or k == "max_spice"},
            "pending": (out.get("pending") or {}).get("kind")})
    except DomainError as e:
        emit("text", {"text": e.message})
        emit("error", e.as_dict())
    except Exception:
        log.exception("turn failed")
        emit("text", {"text": "Something broke on my side. Nothing was ordered. Please try again."})
        emit("error", {"code": "INTERNAL_ERROR", "message": "Turn failed", "details": {}})
    finally:
        if token:
            with contextlib.suppress(Exception):
                async with Session.begin() as db:
                    await revoke_token(db, token)
        ms = (time.perf_counter() - started) * 1000
        stats = dict(deps.stats) if deps else {}
        flagged = stats.pop("injection", False)
        calls = toolbox.calls if toolbox else 0
        emit("done", {"conversation_id": conv_id, "latency_ms": round(ms), "tool_calls": calls, **stats})
        intent = f"button:{body.action.type}" if body.action else stats.pop("intent", "unknown")
        stats.pop("intent", None)
        await record_turn(intent=intent, tool_calls=calls, latency_ms=ms, injection_suspected=flagged,
                          **({"understanding": "grammar"} | stats))
        if flagged:
            await audit("OVERRIDE_REFUSED", user_id=user.user_id, user_kind=user.kind, tool="chat")
        _busy.discard(conv_id)
        queue.put_nowait(None)


@router.post("/chat")
async def chat(body: ChatIn, user: CurrentUser) -> StreamingResponse:
    limiter.check(f"chat:{user.user_id}", 60)
    conv_id, state = await open_conversation(user, body)
    if conv_id in _busy:
        raise DomainError("BUSY", "Genie is still working on your last message.", status=409)
    _busy.add(conv_id)
    queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()
    # Runs on its own: if the browser disconnects, the turn still finishes and is saved.
    task = asyncio.create_task(run_turn(user, body, conv_id, state, queue))

    async def events() -> AsyncIterator[str]:
        yield sse("start", {"conversation_id": conv_id})
        while (item := await queue.get()) is not None:
            yield sse(*item)
        await task

    return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/conversations")
async def conversations(user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    rows = (await db.scalars(select(Conversation).where(Conversation.user_id == user.user_id)
                             .order_by(Conversation.updated_at.desc()).limit(30))).all()
    return [{"id": c.id, "title": c.title, "updated_at": c.updated_at.isoformat()} for c in rows]


@router.get("/conversations/{conversation_id}")
async def messages(conversation_id: str, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    conv = await db.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.user_id:
        raise DomainError("CONVERSATION_NOT_FOUND", "No such conversation.", status=404)
    rows = (await db.scalars(select(ConversationMessage).where(ConversationMessage.conversation_id == conv.id)
                             .order_by(ConversationMessage.id))).all()
    return [{"id": m.id, "role": m.role, "text": m.text, "components": m.components} for m in rows]
