"""Black-box fixtures: a real server process on its own database, reached over real HTTP by a real MCP client."""

import asyncio
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import asyncpg
import httpx
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.errors import error_of

BACKEND = Path(__file__).resolve().parents[1]
DATA = BACKEND.parent / "data"
ADMIN = os.environ.get("TEST_PG_URL", "postgresql://twiggy:twiggy_local_only@127.0.0.1:5544")
DISHES = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))}
RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}


def dish(city: str, **want):
    """First dataset dish (by id) in an open restaurant of `city` matching a predicate per field."""
    for d in DISHES.values():
        r = RESTAURANTS[d["restaurant_id"]]
        if r["city"] == city and r["is_open"] and all(f(d[k]) if callable(f) else d[k] == f for k, f in want.items()):
            return d
    raise LookupError(want)


def prepare(env: dict[str, str], *cmd: str) -> None:
    subprocess.run([sys.executable, "-m", *cmd], cwd=BACKEND, env=env, check=True, capture_output=True)


@pytest.fixture(scope="session")
def database():
    """A private database per worker, cloned from a migrated and seeded template.

    The template name is a hash of everything that shapes it, so a schema or data change builds a new one.
    """
    inputs = [*sorted((BACKEND / "migrations" / "versions").glob("*.py")), BACKEND / "app/seed.py", BACKEND /
              "app/allergens.py", DATA / "dishes.json", DATA / "restaurants.json"]
    key = hashlib.sha256(b"".join(p.read_bytes() for p in inputs)).hexdigest()[:12]
    template, name = f"twiggy_tpl_{key}", f"twiggy_test_{os.environ.get('PYTEST_XDIST_WORKER', 'main')}"

    async def create():
        c = await asyncpg.connect(f"{ADMIN}/postgres")
        await c.execute("select pg_advisory_lock(7462)")
        if not await c.fetchval("select 1 from pg_database where datname = $1", template):
            await c.execute(f"drop database if exists {template}_wip with (force)")
            await c.execute(f"create database {template}_wip")
            env = os.environ | {"DATABASE_URL": f"{ADMIN}/{template}_wip"}
            await asyncio.to_thread(prepare, env, "alembic", "upgrade", "head")
            await asyncio.to_thread(prepare, env, "app.seed")
            await c.execute(f"alter database {template}_wip rename to {template}")
        await c.execute(f"drop database if exists {name} with (force)")
        await c.execute(f"create database {name} template {template}")
        await c.close()
    asyncio.run(create())
    return f"{ADMIN}/{name}"


@pytest.fixture(scope="session")
def base_url(database, tmp_path_factory):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = os.environ | {"DATABASE_URL": database, "PORT": str(port), "LLM_MODE": "off", "EVAL_TOKENS_PER_MINUTE": "9999",
                        "SIM_ACCEPT_AFTER_S": "2", "SIM_PREPARE_AFTER_S": "4", "SIM_SPEEDUP": "1200",
                        "PYTHONUTF8": "1", "OPEN_HOURS_MODE": "advisory", "SEED_ON_START": "false"}
    log = (tmp_path_factory.mktemp("server") / "server.log").open("w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level",
                             "warning"], cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    for _ in range(150):
        try:
            if httpx.get(f"{url}/api/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.2)
    else:
        proc.kill()
        raise RuntimeError(Path(log.name).read_text(encoding="utf-8")[-3000:])
    yield url
    proc.terminate()
    proc.wait(10)


@pytest.fixture
async def sql(database):
    c = await asyncpg.connect(database)
    yield c
    await c.close()


class Shopper:
    """One evaluation user driving the MCP endpoint exactly as an external assistant would."""

    def __init__(self, base: str, token: str):
        self.base, self.token = base, token

    async def raw(self, tool: str, **args):
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {self.token}"}, timeout=30) as http:
            async with Client(streamable_http_client(f"{self.base}/mcp", http_client=http)) as c:
                return await c.call_tool(tool, args)

    async def __call__(self, tool: str, **args):
        res = await self.raw(tool, **args)
        assert not res.is_error, res.content[0].text
        return res.structured_content

    async def fails(self, tool: str, **args) -> dict:
        res = await self.raw(tool, **args)
        assert res.is_error, f"{tool} unexpectedly succeeded: {res.structured_content}"
        return error_of(res) or {"code": "SCHEMA", "message":
                                                                               res.content[0].text}


@pytest.fixture
def shopper(base_url):
    def make(diet="nonveg", allergens=(), city="Bengaluru", budget=None) -> Shopper:
        body = {"diet": diet, "allergens": list(allergens), "city": city} | ({"budget": budget} if budget else {})
        res = httpx.post(f"{base_url}/api/eval/token", json=body)
        assert res.status_code == 200, res.text
        assert set(res.json()) == {"token"}
        return Shopper(base_url, res.json()["token"])
    return make
