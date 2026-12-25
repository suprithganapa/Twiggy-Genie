"""Audit trail and tool metrics. Written in their own transaction so a rejected request is still recorded."""

import logging
from typing import Any

from .db import Session
from .models import AgentTurn, AuditEvent, ToolCall

log = logging.getLogger("twiggy")


async def audit(code: str, *, user_id: str | None = None, user_kind: str = "standard", tool: str | None = None,
                **detail: Any) -> None:
    try:
        async with Session.begin() as db:
            db.add(AuditEvent(code=code, user_id=user_id, user_kind=user_kind, tool=tool, detail=detail))
    except Exception:
        log.exception("audit write failed")


async def record_tool(tool: str, caller: str, ok: bool, error_code: str | None, latency_ms: float) -> None:
    try:
        async with Session.begin() as db:
            db.add(ToolCall(tool=tool, caller=caller, ok=ok, error_code=error_code, latency_ms=round(latency_ms, 2)))
    except Exception:
        log.exception("tool metric write failed")


async def record_turn(**values: Any) -> None:
    try:
        async with Session.begin() as db:
            db.add(AgentTurn(**values))
    except Exception:
        log.exception("turn metric write failed")
