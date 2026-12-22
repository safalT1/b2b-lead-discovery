"""Pipeline orchestration: discovery -> crawl -> extract -> enrich -> verify -> score -> save."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.cache import get_or_set, invalidate, invalidate_dashboard
from app.config import Settings, get_settings
from app.models import (
    Campaign,
    CampaignCompany,
    CampaignRun,
    Company,
    Contact,
    ContactType,
    CrawlJob,
    FieldConfig,
    Person,
    RunStatus,
    SiteStatus,
    Suppression,
)
from app.services.crawler import CrawlResult, crawl_site
from app.services.discovery.base import DiscoveredCompany, Target
from app.services.discovery.sources import run_discovery
from app.services.enrich import classify_industry, detect_tech, find_opportunities
from app.services.extract import Found, email_label, format_address, guess_company_name, parse_phone
from app.services.fields import get_default_collection_fields
from app.services.people import find_people
from app.services.scoring import ScoreInput, score_lead
from app.services.verify import FREE_PROVIDERS, verify_email

log = logging.getLogger(__name__)


def now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:  # SQLite returns naive datetimes
        return dt.replace(tzinfo=timezone.utc)
    return dt


def enabled_fields_for_campaign(campaign: Campaign | None, db: Session | None = None) -> set[str]:
    if campaign and campaign.field_config and isinstance(campaign.field_config, dict):
        colls = campaign.field_config.get("collection_fields")
        if isinstance(colls, list) and colls:
            return set(colls)
    if db is not None and campaign and campaign.created_by_id:
        cfg = db.scalar(select(FieldConfig).where(FieldConfig.user_id == campaign.created_by_id))
        if cfg and isinstance(cfg.collection_fields, list) and cfg.collection_fields:
            return set(cfg.collection_fields)
    return set(get_default_collection_fields())


# ----------------------------------------------------------------------------- suppression


class SuppressionList:
    def __init__(self, db: Session, use_cache: bool = True):
        if use_cache:
            rows = get_or_set(
                "suppression:all",
                30.0,
                lambda: tuple(db.execute(select(Suppression.kind, Suppression.value)).all()),
            )
        else:
            rows = db.execute(select(Suppression.kind, Suppression.value)).all()
        self.emails = {v.lower() for k, v in rows if k == "email"}
        self.domains = {v.lower() for k, v in rows if k == "domain"}

    def domain_blocked(self, domain: str) -> bool:
        d = domain.lower()
        return d in self.domains or any(d.endswith("." + x) for x in self.domains)

    def email_blocked(self, email: str) -> bool:
        e = email.lower()
        return e in self.emails or self.domain_blocked(e.rsplit("@", 1)[-1])


# ----------------------------------------------------------------------------- runs


def campaign_target(c: Campaign) -> Target:
    return Target(
        name=c.name, keywords=list(c.keywords or []), country=c.country, city=c.city,
        industry=c.industry, max_results=c.max_companies, seed_urls=list(c.seed_urls or []),
    )


def create_run(db: Session, campaign: Campaign, trigger: str = "manual") -> CampaignRun:
    run = CampaignRun(campaign_id=campaign.id, status=RunStatus.queued.value, trigger=trigger)
    db.add(run)
    campaign.last_run_at = now()
    db.commit()
    db.refresh(run)
    return run


def has_active_run(db: Session, campaign_id: int) -> bool:
    active = (RunStatus.queued.value, RunStatus.discovering.value, RunStatus.processing.value)
    # Automatically recover runs that have been stuck for >25 minutes
    stuck_cutoff = now() - timedelta(minutes=25)
    stuck_runs = db.scalars(
        select(CampaignRun).where(
            CampaignRun.campaign_id == campaign_id,
            CampaignRun.status.in_(active),
            CampaignRun.started_at < stuck_cutoff,
        )
    ).all()
    for sr in stuck_runs:
        sr.status = RunStatus.failed.value
        sr.finished_at = now()
        sr.error = "Search timed out or stopped unexpectedly. You can run this search again."
    if stuck_runs:
        db.commit()

    return db.scalar(
        select(CampaignRun.id).where(CampaignRun.campaign_id == campaign_id, CampaignRun.status.in_(active)).limit(1)
    ) is not None


def upsert_discovered(db: Session, run: CampaignRun, items: list[DiscoveredCompany],
                      supp: SuppressionList, campaign: Campaign | None = None) -> list[int]:
    """Insert/merge discovered companies; return ids that need (re)processing."""
    s = get_settings()
    fresh_cutoff = now() - timedelta(days=s.refresh_after_days)
    to_process: list[int] = []
    seen_domains: set[str] = set()
    enabled = enabled_fields_for_campaign(campaign, db)
    for it in items:
        d = it.domain
        if d in seen_domains or supp.domain_blocked(d):
            continue
        seen_domains.add(d)
        comp = db.scalar(select(Company).where(Company.domain == d))
        if comp is None:
            try:
                with db.begin_nested():
                    comp = Company(domain=d, website_url=it.website, source=it.source, source_ref=it.source_ref)
                    db.add(comp)
                    db.flush()
                run.new_companies += 1
            except IntegrityError:
                comp = db.scalar(select(Company).where(Company.domain == d))
                if comp is None:
                    continue
        for fld in ("name", "address", "city", "country", "business_status"):
            val = getattr(it, fld)
            if val and not getattr(comp, fld):
                if fld == "name" or fld in enabled:
                    setattr(comp, fld, val[:2].upper() if fld == "country" else val)
        db.flush()
        if it.phone and "phone" in enabled:
            p = parse_phone(it.phone, comp.country)
            if p:
                _add_contact(db, comp, Found("phone", p[0], 0.9, f"source:{it.source}", p[1]))
        if it.email and "email" in enabled and not supp.email_blocked(it.email):
            _add_contact(db, comp, Found("email", it.email.lower(), 0.9, f"source:{it.source}",
                                         email_label(it.email.lower())))
        link = db.get(CampaignCompany, (run.campaign_id, comp.id))
        if link is None:
            try:
                with db.begin_nested():
                    db.add(CampaignCompany(campaign_id=run.campaign_id, company_id=comp.id, run_id=run.id))
                    db.flush()
            except IntegrityError:
                pass
        last = _aware(comp.last_crawled_at)
        if last is None or last < fresh_cutoff:
            to_process.append(comp.id)
    db.commit()
    return to_process


def discover_for_run(db: Session, run_id: int, client: httpx.Client | None = None) -> list[int]:
    run = db.get(CampaignRun, run_id)
    if run is None:
        raise ValueError(f"run {run_id} not found")
    campaign = db.get(Campaign, run.campaign_id)
    if campaign is None:
        raise ValueError(f"campaign for run {run_id} not found")
    run.status = RunStatus.discovering.value
    db.commit()
    items, errors = run_discovery(list(campaign.sources or ["manual"]), campaign_target(campaign), client)
    run.discovered = len(items)
    if errors:
        run.error = "; ".join(errors)[:2000]
    ids = upsert_discovered(db, run, items, SuppressionList(db), campaign=campaign)
    run.total = len(ids)
    if not items and errors:
        run.status = RunStatus.failed.value
        run.finished_at = now()
    elif not ids:
        run.status = RunStatus.completed.value
        run.finished_at = now()
    else:
        run.status = RunStatus.processing.value
    db.commit()
    invalidate_dashboard()
    return ids


def _mark_progress(db: Session, run_id: int | None, ok: bool) -> None:
    if run_id is None:
        return
    col = CampaignRun.processed if ok else CampaignRun.failed
    try:
        db.execute(update(CampaignRun).where(CampaignRun.id == run_id).values({col: col + 1}))
        db.commit()
    except Exception:
        db.rollback()
        log.exception("Failed to increment progress counter for run %s", run_id)
        return

    try:
        row = db.execute(
            select(CampaignRun.status, CampaignRun.processed, CampaignRun.failed, CampaignRun.total)
            .where(CampaignRun.id == run_id)
        ).first()
        if row and row.status == RunStatus.processing.value:
            if (row.processed + row.failed) >= row.total:
                db.execute(
                    update(CampaignRun)
                    .where(CampaignRun.id == run_id, CampaignRun.status == RunStatus.processing.value)
                    .values(status=RunStatus.completed.value, finished_at=now())
                )
                db.commit()
                invalidate_dashboard()
    except Exception:
        db.rollback()
        log.exception("Failed to check or complete status for run %s", run_id)


# ----------------------------------------------------------------------------- per company


def _add_contact(db: Session, comp: Company, f: Found) -> None:
    existing = next((c for c in comp.contacts if c.type == f.type and c.value == f.value), None)
    if existing:
        if f.confidence > existing.confidence:
            existing.confidence = f.confidence
            existing.source_url = f.source_url
        if f.label and not existing.label:
            existing.label = f.label
        return
    comp.contacts.append(
        Contact(type=f.type, value=f.value[:500], label=f.label, source_url=f.source_url[:500],
                confidence=round(f.confidence, 2))
    )


def _describe(cr: CrawlResult) -> str | None:
    for p in cr.pages:
        if p.description and len(p.description) > 30:
            return p.description[:600]
    # Fall back to the first real paragraph of the About page (or homepage).
    ordered = sorted(cr.pages, key=lambda p: 0 if "about" in p.url.lower() else 1)
    for p in ordered:
        for line in p.text.splitlines():
            if 80 <= len(line) <= 1000 and "cookie" not in line.lower() and "@" not in line:
                return line[:600]
    return None


def apply_crawl(db: Session, comp: Company, cr: CrawlResult, *, campaign: Campaign | None,
                supp: SuppressionList, s: Settings) -> None:
    enabled = enabled_fields_for_campaign(campaign, db)
    comp.site_status = cr.site_status
    comp.http_status = cr.http_status
    comp.has_ssl = cr.has_ssl
    comp.response_time_ms = cr.response_time_ms
    comp.final_url = cr.final_url
    comp.last_crawled_at = now()
    comp.crawl_error = cr.error

    all_text = "\n".join(p.text for p in cr.pages)

    # --- company profile
    if cr.pages:
        name = guess_company_name(cr.pages, cr.final_domain or cr.domain)
        if name and not comp.name:
            comp.name = name[:255]
        if "description" in enabled:
            comp.description = _describe(cr) or comp.description
        comp.language = cr.pages[0].lang or comp.language
        for p in cr.pages:
            for org in p.jsonld_orgs:
                full, city, country = format_address(org.get("address"))
                if full and not comp.address and "address" in enabled:
                    comp.address = full
                if city and not comp.city and "city" in enabled:
                    comp.city = city[:120]
                if country and not comp.country and len(country) == 2 and "country" in enabled:
                    comp.country = country.upper()
        if not comp.address and "address" in enabled:
            addr = next((a for p in cr.pages for a in p.address_html if 10 < len(a) < 300), None)
            comp.address = addr
        if "industry" in enabled:
            hint = campaign.industry if campaign else None
            home = cr.pages[0]
            headline = " ".join([home.title, home.site_name, home.description, comp.description or ""])
            comp.industry = classify_industry(all_text, hint, headline=headline) or comp.industry

    # --- contacts
    company_domains = {cr.domain, cr.final_domain or cr.domain}
    merged: dict[tuple[str, str], Found] = {}
    for p in cr.pages:
        for f in p.contacts:
            key = (f.type, f.value)
            if key not in merged or merged[key].confidence < f.confidence:
                merged[key] = f
    def on_domain(email: str) -> bool:
        edom = email.rsplit("@", 1)[-1]
        return edom in company_domains or any(edom.endswith("." + d) for d in company_domains)

    has_own_domain_email = any(f.type == ContactType.email.value and on_domain(f.value) for f in merged.values())
    for f in merged.values():
        if f.type == ContactType.email.value:
            if "email" not in enabled:
                continue
            if supp.email_blocked(f.value):
                continue
            edom = f.value.rsplit("@", 1)[-1]
            if on_domain(f.value):
                f.confidence = min(1.0, f.confidence + 0.05)
            elif edom not in FREE_PROVIDERS and f.label != "third_party":
                if has_own_domain_email:
                    f.confidence, f.label = max(0.1, f.confidence - 0.3), "third_party"
                else:
                    f.confidence = max(0.1, f.confidence - 0.15)
        elif f.type == ContactType.phone.value:
            if "phone" not in enabled:
                continue
        elif f.type == ContactType.social.value:
            if f.label == "linkedin" and "linkedin" not in enabled:
                continue
            if f.label == "facebook" and "facebook" not in enabled:
                continue
            if f.label == "instagram" and "instagram" not in enabled:
                continue
        elif f.type == ContactType.form.value:
            if "contact_form" not in enabled:
                continue
        _add_contact(db, comp, f)

    # --- verify emails (MX) once per crawl
    if "verification_status" in enabled:
        for c in comp.contacts:
            if c.type == ContactType.email.value and (c.verified is None or c.verification_note is None):
                c.verified, c.verification_note = verify_email(c.value)

    # --- people (team/about pages first)
    if "people" in enabled or "job_title" in enabled:
        pages = sorted(cr.pages, key=lambda p: 0 if any(k in p.url.lower() for k in ("team", "about", "leader", "people")) else 1)
        existing_people = {pp.name for pp in comp.people}
        for p in pages:
            for hit in find_people(p.text, p.url):
                if hit.name not in existing_people and len(comp.people) < 30:
                    role_val = (hit.role or "")[:200] or None if "job_title" in enabled else None
                    comp.people.append(Person(name=hit.name, role=role_val, source_url=hit.source_url[:500]))
                    existing_people.add(hit.name)

    # --- technology + opportunities
    if cr.homepage_html:
        if "tech_stack" in enabled:
            comp.tech_stack = detect_tech(cr.homepage_html, cr.headers)
        if "opportunities" in enabled:
            has_form = any(c.type == ContactType.form.value for c in comp.contacts)
            has_email = any(c.type == ContactType.email.value for c in comp.contacts)
            comp.opportunities = find_opportunities(
                html=cr.homepage_html, has_ssl=cr.has_ssl, response_time_ms=cr.response_time_ms,
                tech=comp.tech_stack, has_contact_form=has_form, has_email=has_email,
                slow_ms=int(s.slow_site_seconds * 1000),
            )
    elif cr.site_status in (SiteStatus.down.value, SiteStatus.parked.value):
        if "opportunities" in enabled:
            comp.opportunities = ["Website down or parked - may need a new website"]

    rescore(comp, campaign)


def rescore(comp: Company, campaign: Campaign | None) -> None:
    # "Usable" email: not a third party's and not proven undeliverable.
    emails = [c for c in comp.contacts if c.type == ContactType.email.value and c.label != "third_party"
              and c.verified is not False]
    industry_match = False
    if campaign and campaign.industry:
        industry_match = comp.industry == campaign.industry
    elif campaign and campaign.keywords:
        hay = f"{comp.name or ''} {comp.description or ''}".lower()
        industry_match = any(k.lower() in hay for k in campaign.keywords)
    comp.score, comp.score_breakdown = score_lead(
        ScoreInput(
            site_status=comp.site_status,
            has_verified_email=any(c.verified for c in emails),
            has_any_email=bool(emails),
            has_generic_email=any(c.label == "generic" for c in emails),
            has_phone=any(c.type == ContactType.phone.value for c in comp.contacts),
            has_social=any(c.type == ContactType.social.value for c in comp.contacts),
            has_contact_form=any(c.type == ContactType.form.value for c in comp.contacts),
            people_count=len(comp.people),
            has_address=bool(comp.address),
            industry_match=industry_match,
            opportunities=len(comp.opportunities or []),
            has_name=bool(comp.name),
        )
    )


def process_company(db: Session, company_id: int, run_id: int | None = None,
                    client: httpx.Client | None = None) -> bool:
    """Crawl + enrich one company. Never raises for site-level problems; returns success flag."""
    s = get_settings()
    comp = db.get(Company, company_id)
    if comp is None:
        _mark_progress(db, run_id, ok=False)
        return False
    run = db.get(CampaignRun, run_id) if run_id else None
    campaign = db.get(Campaign, run.campaign_id) if run else None
    if campaign is None:  # refresh job: use the most recent campaign linked to this company
        link = db.scalar(select(CampaignCompany).where(CampaignCompany.company_id == comp.id)
                         .order_by(CampaignCompany.discovered_at.desc()).limit(1))
        campaign = db.get(Campaign, link.campaign_id) if link else None

    # A redelivered task (worker crashed) leaves an orphaned 'running' job behind: close it.
    orphans = db.scalars(select(CrawlJob).where(CrawlJob.company_id == comp.id, CrawlJob.run_id == run_id,
                                                CrawlJob.status == "running")).all()
    for o in orphans:
        o.status, o.error, o.finished_at = "failed", "worker lost; task redelivered", now()
    job = CrawlJob(company_id=comp.id, run_id=run_id, status="running", stage="crawl", started_at=now(),
                   attempts=len(orphans) + 1)
    db.add(job)
    db.commit()
    ok = True
    try:
        region = comp.country or (campaign.country if campaign else None)
        cr = crawl_site(comp.website_url, region=region, settings=s, client=client)
        job.pages_fetched = cr.pages_fetched
        job.stage = "extract"
        apply_crawl(db, comp, cr, campaign=campaign, supp=SuppressionList(db), s=s)
        job.status = "done"
    except Exception as e:  # unexpected bug: record and continue with other companies
        log.exception("processing company %s failed", comp.domain)
        db.rollback()
        comp = db.get(Company, company_id)
        job_or_none = db.get(CrawlJob, job.id)
        if comp is not None:
            comp.crawl_error = f"internal error: {e}"[:1000]
            comp.last_crawled_at = now()
        if job_or_none is not None:
            job_or_none.status = "failed"
            job_or_none.error = str(e)[:1000]
            job_or_none.finished_at = now()
        ok = False
    else:
        job.finished_at = now()
    try:
        db.commit()
    except Exception as commit_err:
        log.exception("Error committing crawl results for company %s: %s", company_id, commit_err)
        db.rollback()
        ok = False
    _mark_progress(db, run_id, ok=ok)
    return ok

