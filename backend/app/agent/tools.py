"""The agent's only route to commerce: the public MCP endpoint, over HTTP, with a short-lived token for this user."""

import asyncio
import time
from collections.abc import Callable
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from ..config import settings
from ..errors import DomainError, error_of

MAX_CALLS = 14
MAX_CALLS_SEVERAL = 28
CALL_TIMEOUT_S = 12.0
READ_ONLY = {"search_restaurants", "get_menu", "view_cart", "optimize_meal", "explain_constraints", "track_order"}


def _summary(name: str, d: dict[str, Any]) -> str:
    match name:
        case "optimize_meal":
            return f"{d['valid']} of {d['considered']} dishes fit" if d["feasible"] else \
                f"0 of {d['considered']} dishes fit; {len(d['negotiation'])} workable changes"
        case "search_restaurants":
            return f"{d['total_matches']} restaurants"
        case "get_menu":
            return f"{len(d['dishes'])} dishes"
        case "preview_order":
            return f"₹{d['total_inr']}, {d['eta_minutes']} min, all checks passed"
        case "place_order":
            return d["status"]
        case "track_order" | "cancel_order":
            return d["status"]
        case "explain_constraints":
            return f"{d['diet']}, {len(d['allergens'])} allergens"
    return f"{d['item_count']} items, ₹{d['total_inr']}"


class Toolbox:
    def __init__(self, client: Client, emit: Callable[[str, dict[str, Any]], None]):
        self.client, self.emit, self.calls = client, emit, 0
        self.most = MAX_CALLS   # a message with several instructions gets a larger, still fixed, allowance

    async def __call__(self, name: str, **args: Any) -> dict[str, Any]:
        args = {k: v for k, v in args.items() if v not in (None, [], ())}
        if self.calls >= self.most:
            raise DomainError("TOOL_LIMIT", "That needed more steps than I allow in one turn.")
        self.calls += 1
        call_id, started = self.calls, time.perf_counter()
        shown = {k: "[confirmation]" if k == "confirmation_id" else v for k, v in args.items()}
        self.emit("tool", {"id": call_id, "name": name, "args": shown, "status": "running"})
        try:
            for attempt in range(2 if name in READ_ONLY else 1):  # writes are never retried blindly
                try:
                    res = await self.client.call_tool(name, args, read_timeout_seconds=CALL_TIMEOUT_S)
                    break
                except Exception:
                    if attempt or name not in READ_ONLY:
                        raise
                    await asyncio.sleep(0.2)
        except Exception as e:
            self.emit("tool", {"id": call_id, "name": name, "args": shown, "status": "error", "summary":
                               type(e).__name__, "ms": round((time.perf_counter() - started) * 1000)})
            raise DomainError("TOOL_UNAVAILABLE", "I could not reach the ordering service.", status=503) from e
        data = res.structured_content or {}
        ms = round((time.perf_counter() - started) * 1000)
        if res.is_error:
            err = error_of(res) or {"code": "INVALID_ARGUMENTS", "message": "The request was not valid.",
                                        "details": {}}
            self.emit("tool", {"id": call_id, "name": name, "args": shown, "status": "blocked", "ms": ms,
                               "summary": err["message"], "code": err["code"]})
            raise DomainError(err["code"], err["message"], **err.get("details", {}))
        self.emit("tool", {"id": call_id, "name": name, "args": shown, "status": "ok", "ms": ms,
                           "summary": _summary(name, data)})
        return data


def http_client(token: str) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=CALL_TIMEOUT_S)


def mcp_client(http: httpx2.AsyncClient) -> Client:
    return Client(streamable_http_client(settings.mcp_url, http_client=http))
