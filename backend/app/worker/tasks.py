"""Background tasks. Each task opens its own DB session."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import httpx
from croniter import croniter
from sqlalchemy import func, select, update

from app.config import get_settings
from app.db import SessionLocal
from app.models import Campaign, CampaignRun, Company, CrawlJob, RunStatus
from app.services import pipeline
from app.worker.celery_app import celery_app

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


@celery_app.task(name="app.worker.tasks.discover_run_task", bind=True, max_retries=2, default_retry_delay=60)
def discover_run_task(self, run_id: int) -> int:
    s = get_settings()
    db = SessionLocal()
    try:
        try:
            ids = pipeline.discover_for_run(db, run_id)
        except Exception as e:
            db.rollback()
            run = db.get(CampaignRun, run_id)
            if run is not None:
                run.status, run.error, run.finished_at = RunStatus.failed.value, f"discovery crashed: {e}"[:2000], _now()
                db.commit()
            log.exception("discovery for run %s failed", run_id)
            return 0
        try:
            if s.environment == "test":
                for cid in ids:
                    process_company_task.apply(args=(cid, run_id))
            elif s.task_always_eager:
                max_workers = min(max(1, s.crawl_concurrency), max(1, len(ids)))
                with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="crawl") as pool:
                    futures = [pool.submit(process_company_task.apply, args=(cid, run_id)) for cid in ids]
                    for fut in as_completed(futures):
                        try:
                            fut.result()
                        except Exception as item_err:
                            log.warning("Worker thread failed during run %s: %s", run_id, item_err)
            else:
                fallback_ids: list[int] = []
                for cid in ids:
                    try:
                        process_company_task.delay(cid, run_id)
                    except Exception as e:
                        log.warning("Celery dispatch failed for company %s (%s); queuing thread fallback", cid, e)
                        fallback_ids.append(cid)
                if fallback_ids:
                    max_workers = min(max(1, s.crawl_concurrency), len(fallback_ids))
                    with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="crawl-fb") as pool:
                        futures = [pool.submit(process_company_task.apply, args=(cid, run_id)) for cid in fallback_ids]
                        for fut in as_completed(futures):
                            try:
                                fut.result()
                            except Exception as item_err:
                                log.warning("Fallback thread failed during run %s: %s", run_id, item_err)
        except Exception as loop_err:
            log.exception("Error during company dispatch loop for run %s: %s", run_id, loop_err)
            run = db.get(CampaignRun, run_id)
            if run is not None and run.status in (RunStatus.queued.value, RunStatus.discovering.value, RunStatus.processing.value):
                run.status = RunStatus.failed.value
                run.error = f"Processing stopped: {loop_err}"[:2000]
                run.finished_at = _now()
                db.commit()

        if s.task_always_eager or s.environment == "test":
            run_row = db.execute(
                select(CampaignRun.status, CampaignRun.processed, CampaignRun.failed, CampaignRun.total)
                .where(CampaignRun.id == run_id)
            ).first()
            if run_row and run_row.status == RunStatus.processing.value and (run_row.processed + run_row.failed) >= run_row.total:
                db.execute(
                    update(CampaignRun)
                    .where(CampaignRun.id == run_id, CampaignRun.status == RunStatus.processing.value)
                    .values(status=RunStatus.completed.value, finished_at=_now())
                )
                db.commit()

        return len(ids)
    finally:
        db.close()


@celery_app.task(name="app.worker.tasks.process_company_task", bind=True, max_retries=1)
def process_company_task(self, company_id: int, run_id: int | None = None) -> bool:
    db = SessionLocal()
    try:
        return pipeline.process_company(db, company_id, run_id)
    finally:
        db.close()


@celery_app.task(name="app.worker.tasks.dispatch_scheduled_task")
def dispatch_scheduled_task() -> int:
    """Start campaigns whose cron schedule is due. Runs every minute from Celery Beat."""
    db = SessionLocal()
    started = 0
    try:
        now = _now()
        campaigns = db.scalars(select(Campaign).where(Campaign.is_active.is_(True), Campaign.schedule_cron.is_not(None))).all()
        for c in campaigns:
            if not c.schedule_cron or not croniter.is_valid(c.schedule_cron):
                continue
            nxt = pipeline._aware(c.next_run_at)
            if nxt is None:
                c.next_run_at = croniter(c.schedule_cron, now).get_next(datetime)
                continue
            if nxt > now:
                continue
            c.next_run_at = croniter(c.schedule_cron, now).get_next(datetime)
            if pipeline.has_active_run(db, c.id):
                log.info("campaign %s still running; skipping scheduled start", c.id)
                continue
            run = pipeline.create_run(db, c, trigger="schedule")
            discover_run_task.delay(run.id)
            started += 1
        db.commit()
        return started
    finally:
        db.close()


@celery_app.task(name="app.worker.tasks.refresh_stale_task")
def refresh_stale_task(limit: int = 200) -> int:
    """Re-crawl leads that have not been checked for `refresh_after_days`."""
    s = get_settings()
    db = SessionLocal()
    try:
        cutoff = _now() - timedelta(days=s.refresh_after_days)
        ids = db.scalars(
            select(Company.id).where(Company.last_crawled_at < cutoff, Company.sales_status != "do_not_contact")
            .order_by(Company.last_crawled_at).limit(limit)
        ).all()
        for cid in ids:
            process_company_task.delay(cid, None)
        return len(ids)
    finally:
        db.close()


@celery_app.task(name="app.worker.tasks.reap_stuck_runs_task")
def reap_stuck_runs_task(hours: int = 6) -> int:
    """Close runs stuck in processing (e.g. worker crashed) so the campaign can run again."""
    db = SessionLocal()
    try:
        cutoff = _now() - timedelta(hours=hours)
        active = (RunStatus.queued.value, RunStatus.discovering.value, RunStatus.processing.value)
        runs = db.scalars(select(CampaignRun).where(CampaignRun.status.in_(active), CampaignRun.started_at < cutoff)).all()
        for r in runs:
            r.status, r.finished_at = RunStatus.completed.value, _now()
            r.error = ((r.error or "") + f"; closed by reaper after {hours}h").strip("; ")
        job_cutoff = _now() - timedelta(minutes=30)  # far beyond the 6 min task time limit
        for j in db.scalars(select(CrawlJob).where(CrawlJob.status == "running", CrawlJob.started_at < job_cutoff)).all():
            j.status, j.error, j.finished_at = "failed", "worker lost", _now()
        db.commit()
        return len(runs)
    finally:
        db.close()


@celery_app.task(name="app.worker.tasks.daily_digest_task")
def daily_digest_task() -> dict:
    """Post a summary of the last 24h to a Slack/Teams-compatible webhook (if configured)."""
    s = get_settings()
    db = SessionLocal()
    try:
        since = _now() - timedelta(days=1)
        new = db.scalar(select(func.count(Company.id)).where(Company.created_at >= since)) or 0
        hot = db.scalars(select(Company).where(Company.created_at >= since, Company.score >= 60)
                         .order_by(Company.score.desc()).limit(10)).all()
        hot_leads = [{"name": c.name or c.domain, "score": c.score} for c in hot]
        summary: dict = {"new_leads": new, "hot_leads": hot_leads}
        if s.digest_webhook_url:
            lines = [f"*LeadBot daily digest*: {new} new leads in the last 24h."]
            lines += [f"• {h['name']} (score {h['score']})" for h in hot_leads]
            try:
                httpx.post(s.digest_webhook_url, json={"text": "\n".join(lines)}, timeout=15)
            except httpx.HTTPError as e:
                log.warning("digest webhook failed: %s", e)
        return summary
    finally:
        db.close()


def enqueue_run(run_id: int) -> None:
    """Start a campaign run in the background.

    With a real broker this hands off to Celery. In eager mode (no Redis) we run it in a
    background thread so the API request returns immediately - except in tests, where
    running synchronously keeps them deterministic.
    """
    s = get_settings()
    if not s.task_always_eager and s.environment != "test":
        try:
            discover_run_task.delay(run_id)
            return
        except Exception as e:
            log.warning("Could not dispatch run %s via Celery (%s).", run_id, e)
            if s.environment != "production":
                log.info("Development fallback: running run %s in background thread", run_id)
                threading.Thread(target=discover_run_task.apply, args=((run_id,),), daemon=True).start()
                return
            db = SessionLocal()
            try:
                run = db.get(CampaignRun, run_id)
                if run is not None:
                    run.status, run.error, run.finished_at = (
                        RunStatus.failed.value,
                        f"Queue error: {e}. Check Redis/Celery worker status.",
                        _now(),
                    )
                    db.commit()
            finally:
                db.close()
            raise
    elif s.environment == "test":
        discover_run_task.apply(args=(run_id,))
    else:
        threading.Thread(target=discover_run_task.apply, args=((run_id,),), daemon=True).start()


def enqueue_company(company_id: int) -> None:
    s = get_settings()
    if not s.task_always_eager and s.environment != "test":
        try:
            process_company_task.delay(company_id, None)
            return
        except Exception as e:
            log.warning("Could not dispatch company %s via Celery (%s).", company_id, e)
            if s.environment != "production":
                threading.Thread(target=process_company_task.apply, args=((company_id, None),), daemon=True).start()
                return
            raise
    elif s.environment == "test":
        process_company_task.apply(args=(company_id, None))
    else:
        threading.Thread(target=process_company_task.apply, args=((company_id, None),), daemon=True).start()
