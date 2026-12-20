"""Dashboard analytics: real-time trends, score buckets, active runs, and recent activity."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.leads import stats as compute_stats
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


@router.get("/dashboard", response_model=DashboardAnalytics)
def dashboard_analytics(
    days: int = Query(14, ge=7, le=60),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DashboardAnalytics:
    base_stats = compute_stats(db=db, _=user)

    # 1) Daily trend over last `days` days (UTC)
    today = datetime.now(timezone.utc).date()
    start_date = today - timedelta(days=days - 1)
    start_dt = datetime(start_date.year, start_date.month, start_date.day, tzinfo=timezone.utc)

    leads_by_day: Counter[str] = Counter()
    for created_at in db.scalars(select(Company.created_at).where(Company.created_at >= start_dt)).all():
        if created_at:
            leads_by_day[created_at.date().isoformat()] += 1

    runs_by_day: Counter[str] = Counter()
    for finished_at in db.scalars(
        select(CampaignRun.finished_at).where(
            CampaignRun.status == RunStatus.completed.value,
            CampaignRun.finished_at.is_not(None),
            CampaignRun.finished_at >= start_dt,
        )
    ).all():
        if finished_at:
            runs_by_day[finished_at.date().isoformat()] += 1

    daily_trend = []
    for offset in range(days):
        d = (start_date + timedelta(days=offset)).isoformat()
        daily_trend.append(
            DailyTrendPoint(
                date=d,
                leads_added=leads_by_day.get(d, 0),
                runs_completed=runs_by_day.get(d, 0),
            )
        )

    # 2) Score distribution buckets & top tech / opportunities
    buckets = {"80-100": 0, "60-79": 0, "35-59": 0, "0-34": 0}
    tech_counts: Counter[str] = Counter()
    opp_counts: Counter[str] = Counter()
    for score, tech, opps in db.execute(select(Company.score, Company.tech_stack, Company.opportunities)).all():
        s = int(score or 0)
        if s >= 80:
            buckets["80-100"] += 1
        elif s >= 60:
            buckets["60-79"] += 1
        elif s >= 35:
            buckets["35-59"] += 1
        else:
            buckets["0-34"] += 1
        for t in tech or []:
            tech_counts[str(t)] += 1
        for o in opps or []:
            opp_counts[str(o)] += 1

    top_tech = [{"name": k, "count": v} for k, v in tech_counts.most_common(8)]
    top_opps = [{"name": k, "count": v} for k, v in opp_counts.most_common(6)]

    # 3) Active runs
    active_statuses = (RunStatus.queued.value, RunStatus.discovering.value, RunStatus.processing.value)
    active_rows = db.execute(
        select(CampaignRun, Campaign.name)
        .join(Campaign, Campaign.id == CampaignRun.campaign_id)
        .where(CampaignRun.status.in_(active_statuses))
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

    # 4) Recent activities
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
