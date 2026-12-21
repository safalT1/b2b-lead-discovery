"""Celery application + periodic schedule (Celery Beat).

Optimized for managed Redis providers such as Upstash (TLS `rediss://`).
"""
from __future__ import annotations

import ssl

from celery import Celery
from celery.schedules import crontab

from app.config import get_settings

s = get_settings()

is_eager = s.task_always_eager
is_tls_redis = not is_eager and s.redis_url.startswith("rediss://")

broker_url = "memory://" if is_eager else s.redis_url
# App tracks all job/run progress in PostgreSQL; disable result backend overhead on Upstash Redis.
backend_url = "cache+memory://" if is_eager else None

ssl_opts = None
if is_tls_redis:
    ssl_opts = {
        "ssl_cert_reqs": ssl.CERT_REQUIRED if s.redis_ssl_verify else ssl.CERT_NONE,
    }

celery_app = Celery("leadbot", broker=broker_url, backend=backend_url, include=["app.worker.tasks"])
celery_app.conf.update(
    task_always_eager=is_eager,
    task_eager_propagates=True,
    task_ignore_result=not is_eager,
    task_acks_late=True,  # if a worker dies mid-task, the task is redelivered
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # fair scheduling for long crawl tasks
    worker_enable_remote_control=False,  # reduces Redis pub/sub chatter on Upstash
    worker_send_task_events=False,
    task_soft_time_limit=300,
    task_time_limit=360,
    task_default_queue="default",
    task_routes={
        "app.worker.tasks.process_company_task": {"queue": "crawl"},
        "app.worker.tasks.discover_run_task": {"queue": "default"},
    },
    result_expires=3600,
    broker_transport_options={
        "visibility_timeout": s.celery_visibility_timeout,
        "fanout_prefix": True,
        "fanout_patterns": True,
    },
    broker_connection_retry_on_startup=not is_eager,
    broker_connection_max_retries=5 if not is_eager else 0,
    broker_use_ssl=ssl_opts,
    redis_backend_use_ssl=ssl_opts if backend_url else None,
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

        kwargs: dict = {"socket_connect_timeout": 3, "socket_timeout": 3}
        if s.redis_url.startswith("rediss://") and not s.redis_ssl_verify:
            kwargs["ssl_cert_reqs"] = None
        client = redis.Redis.from_url(s.redis_url, **kwargs)
        return bool(client.ping())
    except Exception:
        return False
