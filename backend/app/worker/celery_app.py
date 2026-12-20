"""Celery application + periodic schedule (Celery Beat)."""
from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from app.config import get_settings

s = get_settings()

broker_url = "memory://" if s.task_always_eager else s.redis_url
backend_url = "cache+memory://" if s.task_always_eager else s.redis_url

celery_app = Celery("leadbot", broker=broker_url, backend=backend_url, include=["app.worker.tasks"])
celery_app.conf.update(
    task_always_eager=s.task_always_eager,
    task_eager_propagates=True,
    task_acks_late=True,  # if a worker dies mid-task, the task is redelivered
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # fair scheduling for long crawl tasks
    task_soft_time_limit=300,
    task_time_limit=360,
    task_default_queue="default",
    task_routes={
        "app.worker.tasks.process_company_task": {"queue": "crawl"},
        "app.worker.tasks.discover_run_task": {"queue": "default"},
    },
    result_expires=3600,
    broker_transport_options={"visibility_timeout": s.celery_visibility_timeout},
    broker_connection_retry_on_startup=not s.task_always_eager,
    broker_connection_max_retries=3 if not s.task_always_eager else 0,
    timezone="UTC",
    beat_schedule={
        "dispatch-scheduled-campaigns": {"task": "app.worker.tasks.dispatch_scheduled_task", "schedule": 60.0},
        "refresh-stale-leads": {"task": "app.worker.tasks.refresh_stale_task", "schedule": crontab(minute=15, hour=2)},
        "reap-stuck-runs": {"task": "app.worker.tasks.reap_stuck_runs_task", "schedule": crontab(minute="*/30")},
        "daily-digest": {"task": "app.worker.tasks.daily_digest_task", "schedule": crontab(minute=0, hour=3)},
    },
)


def check_redis_health() -> bool | None:
    """Return True/False when Redis broker is configured, None in eager/local mode."""
    if s.task_always_eager or s.environment == "test":
        return None
    try:
        import redis

        client = redis.Redis.from_url(s.redis_url, socket_connect_timeout=2, socket_timeout=2)
        return bool(client.ping())
    except Exception:
        return False
