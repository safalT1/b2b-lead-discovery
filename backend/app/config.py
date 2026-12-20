"""Application settings, loaded from environment variables / .env file."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
_ENV_FILE = ROOT_DIR / ".env" if (ROOT_DIR / ".env").exists() else Path(".env")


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
    frontend_dir: str = ""

    # --- Security -----------------------------------------------------------
    secret_key: str = Field(default="change-me-in-production-please-32+chars")
    access_token_minutes: int = 60 * 12
    admin_email: str = "admin@example.com"
    admin_password: str = "admin12345"  # noqa: S105 - dev default; refused in production
    cors_origins: list[str] = []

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
    # Public Overpass servers are often overloaded (504/429): we retry and fall back in this order.
    overpass_urls: list[str] = [
        "https://overpass-api.de/api/interpreter",
        "https://overpass.kumi.systems/api/interpreter",
        "https://overpass.private.coffee/api/interpreter",
    ]
    nominatim_url: str = "https://nominatim.openstreetmap.org/search"
    photon_url: str = "https://photon.komoot.io/api/"
    wikidata_url: str = "https://query.wikidata.org/sparql"
    discovery_timeout: float = 60.0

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
