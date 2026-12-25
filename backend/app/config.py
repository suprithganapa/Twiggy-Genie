"""Environment-driven configuration. Every tunable assumption in the system lives here."""

import os
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
ON_RENDER = bool(os.getenv("RENDER"))               # each host sets its own variable in every container
ON_RAILWAY = bool(os.getenv("RAILWAY_PROJECT_ID"))
HOSTED = ON_RENDER or ON_RAILWAY
LOCAL_DB = "postgresql+asyncpg://twiggy:twiggy_local_only@127.0.0.1:5544/twiggy"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env", ".env"), extra="ignore", env_ignore_empty=True)

    database_url: str = LOCAL_DB
    data_dir: Path = ROOT / "data"
    web_dist: Path = ROOT / "frontend" / "dist"
    port: int = 8000
    # The Genie agent reaches its own tools over real HTTP at this address.
    mcp_internal_url: str = ""
    secure_cookies: bool = HOSTED       # public traffic there is always HTTPS
    # The header in which the host's proxy reports the caller. Without one, the address of the connection is used.
    client_ip_header: str = "cf-connecting-ip" if ON_RENDER else "x-real-ip" if ON_RAILWAY else ""
    max_body_bytes: int = 262_144
    catalogue_cache_seconds: int = 60   # menus held in memory for suggestions; orders always read the database
    mcp_calls_per_minute: int = 600     # per account, for outside clients
    log_level: str = "INFO"
    seed_on_start: bool = True
    weather_enabled: bool = False  # uses Open-Meteo with city-centre coordinates only
    group_ttl_minutes: int = 180

    # Any OpenAI-compatible endpoint works: Gemini, Groq, OpenRouter...
    llm_api_key: str = ""
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    llm_model: str = ""
    llm_timeout_s: float = 8.0
    llm_mode: str = "hybrid"  # hybrid: only when the grammar is unsure | always | off
    llm_max_calls_per_day: int = 500    # whole site; after that the built-in grammar carries on alone. 0 = no limit
    llm_input_cost_per_mtok_usd: float = 0.0
    llm_output_cost_per_mtok_usd: float = 0.0

    eval_token_enabled: bool = True
    eval_token_ttl_hours: int = 24
    eval_tokens_per_minute: int = 240

    confirmation_ttl_seconds: int = 600
    high_value_threshold_inr: int = 2000
    max_quantity_per_item: int = 50

    # Travel model: haversine distance x road factor / average speed.
    road_factor: float = 1.3
    avg_speed_kmph: float = 25.0

    # advisory: `is_open` decides, listed hours only warn. strict: both decide.
    open_hours_mode: str = "advisory"

    # Order simulator (wall-clock seconds, then compressed minutes).
    sim_accept_after_s: int = 15
    sim_prepare_after_s: int = 60
    sim_speedup: float = 20.0

    @field_validator("llm_api_key", "llm_model", "llm_base_url", "database_url")
    @classmethod
    def _trimmed(cls, v: str) -> str:
        return v.strip()    # a pasted value often brings a space or newline with it

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key and self.llm_model) and self.llm_mode != "off"

    @property
    def mcp_url(self) -> str:
        return self.mcp_internal_url or f"http://127.0.0.1:{self.port}/mcp"


def database_address(url: str) -> tuple[str, str]:
    """Turn the address a host hands out into one asyncpg accepts, and say how to encrypt: "", "require" or "verify"."""
    if not url.startswith(("postgres://", "postgresql://")):
        return url, ""
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    mode = query.pop("sslmode", "")
    query.pop("channel_binding", None)      # asyncpg does not know it; on Neon the certificate is verified instead
    place = parts.netloc
    neon = (parts.hostname or "").endswith(".neon.tech")
    if neon:    # one process with its own pool: Neon advises a direct connection, and its pooler drops session state
        place = place.replace("-pooler.", ".")
    ssl = "verify" if neon or mode.startswith("verify") else "require" if mode == "require" else ""
    return urlunsplit(("postgresql+asyncpg", place, parts.path, urlencode(query), "")), ssl


settings = Settings()
if HOSTED and settings.database_url == LOCAL_DB:
    raise SystemExit("DATABASE_URL is not set. Add it to this service's environment variables: the connection string from "
                     "your Neon project, or ${{Postgres.DATABASE_URL}} on Railway.")
settings.database_url, DATABASE_SSL = database_address(settings.database_url)
