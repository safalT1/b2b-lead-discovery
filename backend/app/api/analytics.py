"""Dashboard analytics: real-time trends, score buckets, active runs, and recent activity.

Every extra query costs a network round trip to Supabase, so the aggregates are
merged into a few statements and the expensive parts are cached for a short time.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, literal_column, select
from sqlalchemy.orm import Session

from app.api.leads import stats as compute_stats
from app.cache import get_or_set
from app.db import get_db
from app.models import (
    Campaign,
    CampaignRun,
    Company,
    LeadActivity,
    RunStatus,
    User,
)
from app.schemas import (
    ActiveRunSummary,
    DailyTrendPoint,
    DashboardAnalytics,
    RecentActivityItem,
)
from app.security import get_current_user

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

ACTIVE_STATUSES = (RunStatus.queued.value, RunStatus.discovering.value, RunStatus.processing.value)

# Statistics change slowly (crawls finish every few seconds at most), so a short
# cache removes the repeated full-table scans from polling dashboards.
STATS_TTL = 20.0
HEAVY_TTL = 60.0


def _daily_trend(db: Session, days: int) -> list[DailyTrendPoint]:
    today = datetime.now(timezone.utc).date()
    start_date = today - timedelta(days=days - 1)
    start_dt = datetime(start_date.year, start_date.month, start_date.day, tzinfo=timezone.utc)

    lead_day = func.date(Company.created_at)
    run_day = func.date(CampaignRun.finished_at)
    # Both series in one round trip (a remote query costs ~175 ms).
    rows = db.execute(
        select(literal_column("'lead'").label("kind"), lead_day.label("day"), func.count().label("n"))
        .where(Company.created_at >= start_dt)
        .group_by(lead_day)
        .union_all(
            select(literal_column("'run'").label("kind"), run_day.label("day"), func.count().label("n"))
            .where(
                CampaignRun.status == RunStatus.completed.value,
                CampaignRun.finished_at.is_not(None),
                CampaignRun.finished_at >= start_dt,
            )
            .group_by(run_day)
        )
    ).all()
    leads_by_day: dict[str, int] = {}
    runs_by_day: dict[str, int] = {}
    for kind, day, count in rows:
        if day is None:
            continue
        (leads_by_day if kind == "lead" else runs_by_day)[str(day)] = count

    return [
        DailyTrendPoint(
            date=(start_date + timedelta(days=offset)).isoformat(),
            leads_added=leads_by_day.get((start_date + timedelta(days=offset)).isoformat(), 0),
            runs_completed=runs_by_day.get((start_date + timedelta(days=offset)).isoformat(), 0),
        )
        for offset in range(days)
    ]


def _score_buckets_and_signals(db: Session) -> tuple[dict[str, int], list[dict], list[dict]]:
    """Score distribution plus detected tech / opportunity counters (heaviest query)."""
    bucket = case(
        (Company.score >= 80, literal_column("'80-100'")),
        (Company.score >= 60, literal_column("'60-79'")),
        (Company.score >= 35, literal_column("'35-59'")),
        else_=literal_column("'0-34'"),
    )
    buckets = {"80-100": 0, "60-79": 0, "35-59": 0, "0-34": 0}
    for name, count in db.execute(
        select(bucket.label("bucket"), func.count()).group_by(bucket)
    ).all():
        if name in buckets:
            buckets[name] = count

    tech_counts: Counter[str] = Counter()
    opp_counts: Counter[str] = Counter()
    for tech, opps in db.execute(select(Company.tech_stack, Company.opportunities)).all():
        for t in tech or []:
            tech_counts[str(t)] += 1
        for o in opps or []:
            opp_counts[str(o)] += 1

    top_tech = [{"name": k, "count": v} for k, v in tech_counts.most_common(8)]
    top_opps = [{"name": k, "count": v} for k, v in opp_counts.most_common(6)]
    return buckets, top_tech, top_opps


@router.get("/dashboard", response_model=DashboardAnalytics)
def dashboard_analytics(
    days: int = Query(14, ge=7, le=60),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DashboardAnalytics:
    base_stats = compute_stats(db=db, _=user)
    daily_trend = _daily_trend(db, days)

    buckets, top_tech, top_opps = get_or_set(
        f"analytics:heavy:{days}", HEAVY_TTL, lambda: _score_buckets_and_signals(db)
    )

    # Active runs (live, never cached: the UI shows progress bars).
    active_rows = db.execute(
        select(CampaignRun, Campaign.name)
        .join(Campaign, Campaign.id == CampaignRun.campaign_id)
        .where(CampaignRun.status.in_(ACTIVE_STATUSES))
        .order_by(CampaignRun.id.desc())
        .limit(10)
    ).all()
    active_runs = [
        ActiveRunSummary(
            id=r.id,
            campaign_id=r.campaign_id,
            campaign_name=cname,
            status=r.status,
            discovered=r.discovered,
            new_companies=r.new_companies,
            total=r.total,
            processed=r.processed,
            failed=r.failed,
            started_at=r.started_at,
        )
        for r, cname in active_rows
    ]

    act_rows = db.execute(
        select(LeadActivity, Company.name, Company.domain, User.full_name, User.email)
        .join(Company, Company.id == LeadActivity.company_id)
        .outerjoin(User, User.id == LeadActivity.user_id)
        .order_by(LeadActivity.id.desc())
        .limit(12)
    ).all()
    recent_activities = [
        RecentActivityItem(
            id=a.id,
            company_id=a.company_id,
            company_name=cname or cdomain,
            company_domain=cdomain,
            user_name=uname or uemail,
            action=a.action,
            from_value=a.from_value,
            to_value=a.to_value,
            note=a.note,
            created_at=a.created_at,
        )
        for a, cname, cdomain, uname, uemail in act_rows
    ]

    return DashboardAnalytics(
        stats=base_stats,
        daily_trend=daily_trend,
        score_buckets=buckets,
        top_tech_stack=top_tech,
        top_opportunities=top_opps,
        active_runs=active_runs,
        recent_activities=recent_activities,
    )


@router.get("/live")
def live_runs(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> dict:
    """Cheap endpoint for the top bar badge: one query, no aggregates."""
    rows = db.execute(
        select(CampaignRun.id, CampaignRun.campaign_id, CampaignRun.status, Campaign.name)
        .join(Campaign, Campaign.id == CampaignRun.campaign_id)
        .where(CampaignRun.status.in_(ACTIVE_STATUSES))
        .order_by(CampaignRun.id.desc())
        .limit(10)
    ).all()
    return {
        "active_runs": len(rows),
        "running": [
            {"id": r[0], "campaign_id": r[1], "status": r[2], "campaign_name": r[3]} for r in rows
        ],
    }
