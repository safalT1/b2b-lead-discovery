"""Application settings, loaded from environment variables / .env file."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
_ENV_FILE = ROOT_DIR / ".env" if (ROOT_DIR / ".env").exists() else Path(".env")


def normalize_database_url(url: str) -> str:
    """Normalize PostgreSQL URLs (e.g. Supabase/Render) to use SQLAlchemy psycopg3 driver."""
    raw = (url or "").strip()
    if raw.startswith("postgres://"):
        raw = "postgresql+psycopg://" + raw[len("postgres://") :]
    elif raw.startswith("postgresql://"):
        raw = "postgresql+psycopg://" + raw[len("postgresql://") :]
    return raw


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(_ENV_FILE), env_file_encoding="utf-8", extra="ignore")

    # --- Core ---------------------------------------------------------------
    app_name: str = "Gurkha Labs LeadBot"
    environment: str = "development"  # development | production | test
    database_url: str = "sqlite:///./database/leadbot.db"
    redis_url: str = "redis://localhost:6379/0"
    # Run Celery tasks inline (no Redis/worker needed). Handy for local dev & tests.
    task_always_eager: bool = False
    # If a worker dies, its unfinished tasks are redelivered after this many seconds.
    # Must be longer than the longest task (task_time_limit = 360s).
    celery_visibility_timeout: int = 900
    # Optional explicit path to frontend static directory
    frontend_dir: str = ""
    # Skip TLS certificate verification for rediss:// only if explicitly needed
    redis_ssl_verify: bool = True

    # --- Security -----------------------------------------------------------
    secret_key: str = Field(default="change-me-in-production-please-32+chars")
    access_token_minutes: int = 60 * 12
    admin_email: str = "admin@example.com"
    admin_password: str = "admin12345"  # noqa: S105 - dev default; refused in production
    # NoDecode: the value may be empty or comma-separated, so our validator parses it.
    cors_origins: Annotated[list[str], NoDecode] = []

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_db_url(cls, v: Any) -> str:
        return normalize_database_url(str(v))

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, v: Any) -> list[str]:
        if v is None or v == "":
            return []
        if isinstance(v, list):
            return [str(item).strip().rstrip("/") for item in v if str(item).strip()]
        if isinstance(v, str):
            raw = v.strip()
            if raw.startswith("["):
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, list):
                        return [str(item).strip().rstrip("/") for item in parsed if str(item).strip()]
                except json.JSONDecodeError:
                    pass
            return [part.strip().rstrip("/") for part in raw.split(",") if part.strip()]
        return []

    @field_validator("overpass_urls", mode="before")
    @classmethod
    def _parse_overpass_urls(cls, v: Any) -> list[str]:
        """Accept a JSON list or a comma-separated string from the environment."""
        if v is None or v == "":
            return []
        if isinstance(v, list):
            return [str(item).strip() for item in v if str(item).strip()]
        raw = str(v).strip()
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            except json.JSONDecodeError:
                pass
        return [part.strip() for part in raw.split(",") if part.strip()]

    # --- Crawler ------------------------------------------------------------
    user_agent: str = (
        "LeadBot/1.0 (+https://example.com/bot; business contact discovery; respects robots.txt)"
    )
    request_timeout: float = 15.0
    max_pages_per_site: int = 8
    max_page_bytes: int = 3_000_000
    per_domain_delay: float = 1.0  # seconds between requests to the same site
    crawl_concurrency: int = 5  # bounded parallel site crawls in single-process / fallback mode
    respect_robots_txt: bool = True
    # SSRF protection: refuse to crawl private / loopback addresses.
    allow_private_networks: bool = False
    use_playwright: bool = False  # optional JS rendering fallback
    slow_site_seconds: float = 4.0

    # --- Verification -------------------------------------------------------
    verify_email_mx: bool = True
    dns_timeout: float = 5.0

    # --- Discovery sources --------------------------------------------------
    google_places_api_key: str = ""
    geoapify_api_key: str = ""  # Geoapify Places API key (free tier: 3000 req/day)
    # Public Overpass servers are often overloaded (502/504/429): we try each in order.
    # overpass-api.de is authoritative but often at capacity, so the French mirror
    # (same global data, much faster) goes first. Replacements were checked live:
    # kumi.systems and private.coffee answer every query with a broken-database error.
    overpass_urls: Annotated[list[str], NoDecode] = [
        "https://overpass.openstreetmap.fr/api/interpreter",
        "https://overpass-api.de/api/interpreter",
    ]
    nominatim_url: str = "https://nominatim.openstreetmap.org/search"
    photon_url: str = "https://photon.komoot.io/api/"
    wikidata_url: str = "https://query.wikidata.org/sparql"
    discovery_timeout: float = 45.0
    discovery_connect_timeout: float = 10.0  # fail fast when a host is unreachable
    discovery_attempts: int = 2  # tries per provider/mirror, with backoff between them

    # --- Scheduling ---------------------------------------------------------
    refresh_after_days: int = 60
    digest_webhook_url: str = ""  # Slack/Teams-compatible incoming webhook (optional)

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def resolved_frontend_dir(self) -> Path:
        if self.frontend_dir:
            return Path(self.frontend_dir)
        for candidate in (ROOT_DIR / "frontend", BACKEND_DIR / "frontend", Path("/app/frontend")):
            if candidate.exists():
                return candidate
        return ROOT_DIR / "frontend"


@lru_cache
def get_settings() -> Settings:
    return Settings()
