import ipaddress
import json
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from ..accounts import UserContext, load_context
from ..config import settings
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
    context = await load_context(db, found[0].id)
    # Hand the connection back. A streamed reply can outlive this by minutes, and its own work needs connections too.
    await db.commit()
    return context


CurrentUser = Annotated[UserContext, Depends(current_user)]


def client_ip(request: Request) -> str:
    """The caller's address for rate limits. One IPv6 household owns a whole /64, so that counts as one caller."""
    given = request.headers.get(settings.client_ip_header, "") if settings.client_ip_header else ""
    host = given.strip() or (request.client.host if request.client else "unknown")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host[:64]
    return str(ipaddress.ip_network(f"{ip}/64", strict=False)) if ip.version == 6 and not ip.ipv4_mapped else host


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
