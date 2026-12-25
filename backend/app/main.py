import asyncio
import hashlib
import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text

from . import orders
from .agent import llm
from .api import auth, chat, commerce, groups, landing, mission
from .config import settings
from .db import Session, engine
from .errors import DomainError
from .mcp_server import BodyLimit, McpGateway, server
from .seed import seed


class JsonFormatter(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        out = {"at": self.formatTime(r), "level": r.levelname, "logger": r.name, "message": r.getMessage()}
        out |= getattr(r, "fields", {})
        if r.exc_info:
            out["exception"] = self.formatException(r.exc_info)
        return json.dumps(out, ensure_ascii=False)


handler = logging.StreamHandler()
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=settings.log_level, handlers=[handler], force=True)
for noisy in ("httpx", "httpx2", "mcp", "uvicorn.access"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("twiggy")


# Identifies the running code, so an evaluation can prove which build it measured.
BUILD = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(Path(__file__).parent.rglob("*.py")))).hexdigest()[:10]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if settings.seed_on_start:
        log.info("dataset ready", extra={"fields": await seed()})
    task, naming = asyncio.create_task(orders.run_simulator()), asyncio.create_task(llm.identify())
    async with server.session_manager.run():
        yield
    task.cancel()
    naming.cancel()
    await engine.dispose()


api = FastAPI(title="Twiggy Genie", version="1.0.0", lifespan=lifespan, docs_url="/api/docs",
              openapi_url="/api/openapi.json", redoc_url=None)
for module in (auth, commerce, chat, groups, landing, mission):
    api.include_router(module.router)


@api.exception_handler(DomainError)
async def domain_error(_: Request, e: DomainError) -> JSONResponse:
    return JSONResponse({"error": e.as_dict()}, status_code=e.status)


@api.exception_handler(RequestValidationError)
async def bad_request(_: Request, e: RequestValidationError) -> JSONResponse:
    problems = [{"field": ".".join(str(p) for p in x["loc"][1:]), "problem": x["msg"]} for x in e.errors()]
    first = f"{problems[0]['field']}: {problems[0]['problem']}" if problems else "Invalid request."
    return JSONResponse({"error": {"code": "INVALID_REQUEST", "message": first, "details": {"problems": problems}}},
                        status_code=422)


@api.middleware("http")
async def observe(request: Request, call_next: Any) -> Any:
    started = time.perf_counter()
    response = await call_next(request)
    response.headers.update({
        "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin",
        "Permissions-Policy": "camera=(), geolocation=(), microphone=(self)"})
    if settings.secure_cookies:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if not request.url.path.startswith("/api/docs"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    if request.url.path.startswith("/api") and request.url.path not in ("/api/health", "/api/live"):
        log.info("request", extra={"fields": {"method": request.method, "path": request.url.path, "status":
                 response.status_code, "ms": round((time.perf_counter() - started) * 1000, 1)}})
    return response


@api.api_route("/api/live", methods=["GET", "HEAD"], tags=["system"])
async def live() -> dict[str, str]:
    """For the host's health check and uptime monitors, which ask all day. Must not touch, and so wake, the database."""
    return {"status": "ok"}


@api.get("/api/health", tags=["system"])
async def health() -> dict[str, Any]:
    async with Session() as db:
        dishes = await db.scalar(text("select count(*) from dishes"))
    return {"status": "ok", "build": BUILD, "dishes": dishes, "mcp_endpoint": "/mcp",
            "understanding": "llm+grammar" if settings.llm_enabled else "grammar",
            "mode": settings.llm_mode if settings.llm_enabled else "grammar", "model": llm.served_model()}


@api.get("/{path:path}", include_in_schema=False)
async def web(path: str) -> Any:
    if path.startswith("api"):
        raise DomainError("NOT_FOUND", "No such endpoint.", status=404)
    root = settings.web_dist.resolve()
    target = (root / path).resolve()
    if target.is_relative_to(root) and target.is_file():
        cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
        return FileResponse(target, headers={"Cache-Control": cache})
    if (root / "index.html").is_file():
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})
    return JSONResponse({"service": "twiggy-genie", "web": "not built", "docs": "/api/docs", "mcp": "/mcp"})


app = BodyLimit(McpGateway(api))
