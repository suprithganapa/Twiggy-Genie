"""Passwords (Argon2id), opaque bearer tokens (only SHA-256 digests are stored) and rate limiting."""

import hashlib
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .errors import DomainError
from .models import AccessToken, User, now

_hasher = PasswordHasher()
_DUMMY = _hasher.hash(secrets.token_hex(16))


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    """Always does the Argon2 work, so response time does not reveal whether an account exists."""
    try:
        return _hasher.verify(hashed or _DUMMY, password) and hashed is not None
    except (Argon2Error, InvalidHashError):
        return False


async def issue_token(db: AsyncSession, user_id: str, scope: str, ttl: timedelta) -> str:
    raw = f"tg_{scope}_{secrets.token_urlsafe(32)}"
    db.add(AccessToken(token_hash=digest(raw), user_id=user_id, scope=scope, expires_at=now() + ttl))
    await db.flush()
    return raw


async def resolve_token(db: AsyncSession, raw: str) -> tuple[User, str] | None:
    row = (await db.execute(
        select(User, AccessToken.scope).join(AccessToken, AccessToken.user_id == User.id)
        .where(AccessToken.token_hash == digest(raw), AccessToken.revoked_at.is_(None),
               AccessToken.expires_at > now()))).first()
    return (row[0], row[1]) if row else None


async def revoke_token(db: AsyncSession, raw: str) -> None:
    await db.execute(update(AccessToken).where(AccessToken.token_hash == digest(raw)).values(revoked_at=now()))


class RateLimiter:
    """Sliding window, per process. Enough for a single-instance deployment."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window_s: float = 60) -> None:
        t, hits = time.monotonic(), self._hits[key]
        while hits and hits[0] < t - window_s:
            hits.popleft()
        if len(hits) >= limit:
            raise DomainError("RATE_LIMITED", "Too many requests. Please wait a moment.", status=429)
        hits.append(t)
        if len(self._hits) > 5000:
            self._hits = defaultdict(deque, {k: v for k, v in self._hits.items() if v and v[-1] > t - window_s})


limiter = RateLimiter()
