"""Campaign management: define what to search for, run now or on a schedule."""
from __future__ import annotations

from datetime import datetime, timezone

from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cache import invalidate_dashboard
from app.db import get_db
from app.models import Campaign, CampaignCompany, CampaignRun, Role, RunStatus, User
from app.schemas import CampaignCreate, CampaignOut, CampaignUpdate, RunOut
from app.security import get_current_user, require_role
from app.services import pipeline
from app.services.discovery.sources import SOURCES
from app.worker.tasks import enqueue_run

router = APIRouter(prefix="/api/campaigns", tags=["campaigns"])


def _next_run(cron: str | None) -> datetime | None:
    return croniter(cron, datetime.now(timezone.utc)).get_next(datetime) if cron else None


def _out(db: Session, c: Campaign) -> CampaignOut:
    out = CampaignOut.model_validate(c)
    out.lead_count = db.scalar(select(func.count()).where(CampaignCompany.campaign_id == c.id)) or 0
    latest = db.scalar(select(CampaignRun).where(CampaignRun.campaign_id == c.id).order_by(CampaignRun.id.desc()).limit(1))
    out.latest_run = RunOut.model_validate(latest) if latest else None
    return out


def _check_sources(sources: list[str], seed_urls: list[str]) -> None:
    for s in sources:
        if not SOURCES[s].is_configured():
            raise HTTPException(status_code=400, detail=f"Source '{s}' is not configured (missing API key)")
    if sources == ["manual"] and not seed_urls:
        raise HTTPException(status_code=400, detail="The 'manual' source needs at least one seed URL")


@router.get("", response_model=list[CampaignOut])
def list_campaigns(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> list[CampaignOut]:
    """One query for campaigns, one for lead counts, one for the latest run of each.

    The previous version ran two queries per campaign, which cost ~8s on a
    remote database with a few dozen campaigns.
    """
    campaigns = db.scalars(select(Campaign).order_by(Campaign.id.desc())).all()
    if not campaigns:
        return []
    ids = [c.id for c in campaigns]
    counts = dict(
        db.execute(
            select(CampaignCompany.campaign_id, func.count())
            .where(CampaignCompany.campaign_id.in_(ids))
            .group_by(CampaignCompany.campaign_id)
        ).all()
    )
    latest_ids = (
        select(func.max(CampaignRun.id))
        .where(CampaignRun.campaign_id.in_(ids))
        .group_by(CampaignRun.campaign_id)
    )
    latest = {r.campaign_id: r for r in db.scalars(select(CampaignRun).where(CampaignRun.id.in_(latest_ids))).all()}
    out: list[CampaignOut] = []
    for c in campaigns:
        item = CampaignOut.model_validate(c)
        item.lead_count = counts.get(c.id, 0)
        run = latest.get(c.id)
        item.latest_run = RunOut.model_validate(run) if run else None
        out.append(item)
    return out


@router.post("", response_model=CampaignOut, status_code=201)
def create_campaign(body: CampaignCreate, db: Session = Depends(get_db),
                    user: User = Depends(require_role(Role.sales))) -> CampaignOut:
    _check_sources(body.sources, body.seed_urls)
    if "osm" in body.sources and not (body.country or body.city):
        raise HTTPException(status_code=400, detail="OpenStreetMap discovery needs a country or city")
    if "geoapify" in body.sources and not (body.country or body.city):
        raise HTTPException(status_code=400, detail="Geoapify discovery needs a country or city")
    c = Campaign(**body.model_dump(), created_by_id=user.id)
    c.next_run_at = _next_run(c.schedule_cron)
    db.add(c)
    db.commit()
    db.refresh(c)
    invalidate_dashboard()
    return _out(db, c)


@router.get("/{campaign_id}", response_model=CampaignOut)
def get_campaign(campaign_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> CampaignOut:
    c = db.get(Campaign, campaign_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return _out(db, c)


@router.patch("/{campaign_id}", response_model=CampaignOut)
def update_campaign(campaign_id: int, body: CampaignUpdate, db: Session = Depends(get_db),
                    _: User = Depends(require_role(Role.sales))) -> CampaignOut:
    c = db.get(Campaign, campaign_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    data = body.model_dump(exclude_unset=True)
    # Re-validate the merged campaign using the create schema's validators.
    try:
        current = CampaignCreate.model_validate(c, from_attributes=True).model_dump()
        merged = CampaignCreate.model_validate({**current, **data})
    except ValidationError as e:
        raise HTTPException(status_code=422, detail="; ".join(err["msg"] for err in e.errors())) from None
    _check_sources(merged.sources, merged.seed_urls)
    if "osm" in merged.sources and not (merged.country or merged.city):
        raise HTTPException(status_code=400, detail="OpenStreetMap discovery needs a country or city")
    if "geoapify" in merged.sources and not (merged.country or merged.city):
        raise HTTPException(status_code=400, detail="Geoapify discovery needs a country or city")
    for k, v in merged.model_dump().items():
        setattr(c, k, v)
    if "schedule_cron" in data:
        c.next_run_at = _next_run(c.schedule_cron)
    db.commit()
    db.refresh(c)
    invalidate_dashboard()
    return _out(db, c)


@router.delete("/{campaign_id}", status_code=204)
def delete_campaign(campaign_id: int, db: Session = Depends(get_db), _: User = Depends(require_role(Role.admin))) -> None:
    c = db.get(Campaign, campaign_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    db.delete(c)  # companies are kept (they may belong to other campaigns)
    db.commit()
    invalidate_dashboard()


@router.post("/{campaign_id}/run", response_model=RunOut, status_code=202)
def run_campaign(campaign_id: int, db: Session = Depends(get_db), _: User = Depends(require_role(Role.sales))) -> RunOut:
    c = db.get(Campaign, campaign_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if pipeline.has_active_run(db, c.id):
        raise HTTPException(status_code=409, detail="This campaign is already running")
    run = pipeline.create_run(db, c, trigger="manual")
    enqueue_run(run.id)
    db.refresh(run)
    invalidate_dashboard()
    return RunOut.model_validate(run)


@router.post("/{campaign_id}/reset", response_model=CampaignOut)
def reset_campaign(campaign_id: int, db: Session = Depends(get_db), _: User = Depends(require_role(Role.sales))) -> CampaignOut:
    c = db.get(Campaign, campaign_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    active = (RunStatus.queued.value, RunStatus.discovering.value, RunStatus.processing.value)
    runs = db.scalars(select(CampaignRun).where(CampaignRun.campaign_id == campaign_id, CampaignRun.status.in_(active))).all()
    for r in runs:
        r.status = RunStatus.failed.value
        r.finished_at = datetime.now(timezone.utc)
        r.error = "Search was reset by user"
    db.commit()
    invalidate_dashboard()
    return _out(db, c)


@router.get("/{campaign_id}/runs", response_model=list[RunOut])
def list_runs(campaign_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> list[CampaignRun]:
    return list(db.scalars(select(CampaignRun).where(CampaignRun.campaign_id == campaign_id)
                           .order_by(CampaignRun.id.desc()).limit(50)).all())

