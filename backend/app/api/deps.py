import json
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from ..accounts import UserContext, load_context
from ..db import get_db
from ..errors import DomainError
from ..security import resolve_token

COOKIE = "tg_session"
Db = Annotated[AsyncSession, Depends(get_db)]


def raw_token(request: Request) -> str | None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and value:
        return value.strip()
    cookie = request.cookies.get(COOKIE)
    # A cookie is attached by the browser on its own, so writes must also carry a header another site cannot send.
    if cookie and request.method not in ("GET", "HEAD") and request.headers.get("x-genie-client") != "web":
        raise DomainError("CSRF_REJECTED", "Missing client header.", status=403)
    return cookie


async def current_user(request: Request, db: Db) -> UserContext:
    raw = raw_token(request)
    found = await resolve_token(db, raw) if raw else None
    if not found:
        raise DomainError("UNAUTHENTICATED", "Please sign in.", status=401)
    return await load_context(db, found[0].id)


CurrentUser = Annotated[UserContext, Depends(current_user)]


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
