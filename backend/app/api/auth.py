from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .. import memory
from ..accounts import ProfileIn, create_user, load_context, write_profile
from ..config import settings
from ..errors import DomainError
from ..models import User
from ..security import hash_password, issue_token, limiter, revoke_token, verify_password
from .deps import COOKIE, CurrentUser, Db, client_ip, raw_token

router = APIRouter(prefix="/api")
SESSION = timedelta(days=14)


class SignUp(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    name: str = Field(min_length=1, max_length=60)
    profile: ProfileIn


class Login(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class Guest(BaseModel):
    name: str = Field(default="Guest", max_length=60)
    profile: ProfileIn


class TokenOut(BaseModel):
    token: str


class PreferenceIn(BaseModel):
    kind: str
    value: str = Field(min_length=1, max_length=80)


async def start_session(db: Any, response: Response, user_id: str) -> dict[str, Any]:
    raw = await issue_token(db, user_id, "web", SESSION)
    response.set_cookie(COOKIE, raw, max_age=int(SESSION.total_seconds()), httponly=True, samesite="strict",
                        secure=settings.secure_cookies, path="/")
    ctx = await load_context(db, user_id)
    await db.commit()
    return ctx.public()


@router.post("/eval/token", tags=["evaluation"])
async def eval_token(profile: ProfileIn, request: Request, db: Db) -> TokenOut:
    """Create a fresh isolated user with this profile and return its MCP bearer token."""
    if not settings.eval_token_enabled:
        raise DomainError("DISABLED", "Evaluation tokens are disabled on this deployment.", status=404)
    limiter.check(f"eval:{client_ip(request)}", settings.eval_tokens_per_minute)
    user = await create_user(db, profile, kind="eval", name="Evaluator")
    token = await issue_token(db, user.id, "eval", timedelta(hours=settings.eval_token_ttl_hours))
    await db.commit()
    return TokenOut(token=token)


@router.post("/auth/signup", tags=["auth"], status_code=201)
async def signup(body: SignUp, request: Request, response: Response, db: Db) -> dict[str, Any]:
    limiter.check(f"signup:{client_ip(request)}", 20)
    try:
        user = await create_user(db, body.profile, kind="standard", name=body.name, email=body.email.lower(),
                                 password_hash=hash_password(body.password))
    except IntegrityError:
        await db.rollback()
        raise DomainError("EMAIL_TAKEN", "An account with that email already exists.", status=409) from None
    return await start_session(db, response, user.id)


@router.post("/auth/login", tags=["auth"])
async def login(body: Login, request: Request, response: Response, db: Db) -> dict[str, Any]:
    limiter.check(f"login:{client_ip(request)}", 20)
    limiter.check(f"login:{body.email.lower()}", 8, 300)
    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if not verify_password(body.password, user.password_hash if user else None) or not user:
        raise DomainError("BAD_CREDENTIALS", "Email or password is incorrect.", status=401)
    return await start_session(db, response, user.id)


@router.post("/auth/guest", tags=["auth"], status_code=201)
async def guest(body: Guest, request: Request, response: Response, db: Db) -> dict[str, Any]:
    limiter.check(f"guest:{client_ip(request)}", 30)
    user = await create_user(db, body.profile, kind="guest", name=body.name)
    return await start_session(db, response, user.id)


@router.post("/auth/logout", tags=["auth"], status_code=204)
async def logout(request: Request, response: Response, db: Db) -> None:
    if raw := raw_token(request):
        await revoke_token(db, raw)
        await db.commit()
    response.delete_cookie(COOKIE, path="/")


@router.get("/me", tags=["profile"])
async def me(user: CurrentUser) -> dict[str, Any]:
    return user.public()


@router.put("/me/profile", tags=["profile"])
async def update_profile(body: ProfileIn, user: CurrentUser, db: Db) -> dict[str, Any]:
    await write_profile(db, user.user_id, body)
    ctx = await load_context(db, user.user_id)
    await db.commit()
    return ctx.public()


@router.post("/me/mcp-token", tags=["profile"], status_code=201)
async def mcp_token(user: CurrentUser, db: Db) -> TokenOut:
    """A 30-day token for connecting Claude, Cursor or MCP Inspector to this account. Shown once."""
    limiter.check(f"mcp:{user.user_id}", 5)
    token = await issue_token(db, user.user_id, "mcp", timedelta(days=30))
    await db.commit()
    return TokenOut(token=token)


@router.get("/memory", tags=["memory"])
async def get_memory(user: CurrentUser, db: Db) -> dict[str, Any]:
    return await memory.profile(db, user)


@router.post("/memory", tags=["memory"])
async def add_memory(body: PreferenceIn, user: CurrentUser, db: Db) -> dict[str, Any]:
    await memory.remember(db, user, body.kind, body.value, "explicit")
    await db.commit()
    return await memory.profile(db, user)


@router.delete("/memory", tags=["memory"])
async def forget(kind: str, value: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    await memory.remember(db, user, kind, value, "forgotten")
    await db.commit()
    return await memory.profile(db, user)
