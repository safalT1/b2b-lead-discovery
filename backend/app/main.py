"""FastAPI application entry point."""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app import db as dbmod
from app.api import analytics, auth, campaigns, leads, settings, suppression
from app.config import get_settings
from app.services.discovery.sources import SOURCES
from app.services.enrich import INDUSTRY_KEYWORDS
from app.worker.celery_app import check_redis_health

log = logging.getLogger("leadbot")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    if s.environment != "production" and s.secret_key.startswith("change-me"):
        log.warning("Using the default SECRET_KEY - set SECRET_KEY in .env before going live")
    default_pw = s.admin_password == "admin12345"  # noqa: S105  # nosec B105 - detecting the default
    weak_key = s.secret_key.startswith("change-me") or len(s.secret_key) < 32
    if s.environment == "production" and (weak_key or default_pw):
        raise RuntimeError("Refusing to start in production: set a random SECRET_KEY (32+ chars) and a non-default ADMIN_PASSWORD")
    if s.is_sqlite:  # dev convenience; production uses Alembic migrations
        from app import models  # noqa: F401
        from sqlalchemy import inspect

        dbmod.Base.metadata.create_all(dbmod.engine)
        with dbmod.engine.begin() as conn:
            insp = inspect(conn)
            if "campaigns" in insp.get_table_names():
                cols = [c["name"] for c in insp.get_columns("campaigns")]
                if "field_config" not in cols:
                    conn.execute(text("ALTER TABLE campaigns ADD COLUMN field_config JSON"))
    from app.security import ensure_admin_user

    with dbmod.SessionLocal() as session:
        ensure_admin_user(session)
    stop = threading.Event()
    if s.task_always_eager and s.environment != "test":
        # No Celery Beat in single-process mode: run the scheduler loop in-process instead.
        threading.Thread(target=_mini_scheduler, args=(stop,), daemon=True, name="mini-scheduler").start()
        log.info("Single-process mode: built-in scheduler started (use Celery Beat in production)")
    yield
    stop.set()


def _mini_scheduler(stop: threading.Event) -> None:
    from app.worker import tasks

    ticks = 0
    while not stop.wait(60):
        ticks += 1
        try:
            tasks.dispatch_scheduled_task()
            if ticks % 30 == 0:
                tasks.reap_stuck_runs_task()
            if ticks % 1440 == 0:
                tasks.refresh_stale_task()
        except Exception:
            log.exception("built-in scheduler tick failed")


def create_app() -> FastAPI:
    s = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = FastAPI(
        title=f"{s.app_name} API",
        version="2.0.0",
        lifespan=lifespan,
        description="Automated B2B lead discovery: find companies, crawl their websites, "
                    "extract contacts, score leads and manage the sales pipeline.",
    )
    # Compress JSON/CSS/JS responses: the leads page alone is ~50 KB uncompressed.
    app.add_middleware(GZipMiddleware, minimum_size=800)

    @app.middleware("http")
    async def static_cache_headers(request: Request, call_next):
        """Let browsers reuse CSS/JS/logo files instead of refetching them each visit."""
        response = await call_next(request)
        path = request.url.path
        if response.status_code == 200 and path.startswith(("/css/", "/js/", "/assets/")):
            response.headers.setdefault("Cache-Control", "public, max-age=600")
        return response

    if s.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=s.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["Content-Disposition"],
        )
    for r in (auth.router, analytics.router, campaigns.router, leads.router, suppression.router, settings.router):
        app.include_router(r)

    @app.get("/api/health", tags=["meta"])
    def health() -> dict:
        ok = True
        try:
            with dbmod.engine.connect() as c:
                c.execute(text("SELECT 1"))
        except Exception:
            ok = False
        redis_ok = check_redis_health()
        overall = ok and (redis_ok is not False)
        out: dict = {"status": "ok" if overall else "degraded", "database": ok, "mode": "eager" if s.task_always_eager else "celery"}
        if redis_ok is not None:
            out["redis"] = redis_ok
        return out

    @app.get("/api/meta", tags=["meta"])
    def meta() -> dict:
        return {
            "industries": list(INDUSTRY_KEYWORDS),
            "sources": {k: v.is_configured() for k, v in SOURCES.items()},
            "sales_statuses": ["new", "contacted", "replied", "meeting", "won", "lost", "do_not_contact"],
            "site_statuses": ["live", "redirect", "parked", "error", "down", "blocked", "unknown"],
        }

    frontend_dir = s.resolved_frontend_dir
    if frontend_dir.exists():
        for sub in ("assets", "css", "js"):
            subdir = frontend_dir / sub
            if subdir.exists():
                app.mount(f"/{sub}", StaticFiles(directory=subdir), name=f"frontend-{sub}")
        app.mount("/static", StaticFiles(directory=frontend_dir), name="static")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(frontend_dir / "index.html")

    return app


app = create_app()
