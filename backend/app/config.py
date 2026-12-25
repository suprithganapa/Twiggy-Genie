"""Environment-driven configuration. Every tunable assumption in the system lives here."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env", ".env"), extra="ignore", env_ignore_empty=True)

    database_url: str = "postgresql+asyncpg://twiggy:twiggy_local_only@127.0.0.1:5544/twiggy"
    data_dir: Path = ROOT / "data"
    web_dist: Path = ROOT / "frontend" / "dist"
    port: int = 8000
    # The Genie agent reaches its own tools over real HTTP at this address.
    mcp_internal_url: str = ""
    secure_cookies: bool = False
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

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key and self.llm_model) and self.llm_mode != "off"

    @property
    def mcp_url(self) -> str:
        return self.mcp_internal_url or f"http://127.0.0.1:{self.port}/mcp"


settings = Settings()
if settings.database_url.startswith(("postgres://", "postgresql://")):  # Railway / Render style
    settings.database_url = "postgresql+asyncpg://" + settings.database_url.split("://", 1)[1]
