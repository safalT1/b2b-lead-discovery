"""Leads: search, detail, sales pipeline updates, import/export, stats."""
from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from types import SimpleNamespace

from sqlalchemy import Boolean, Float, Select, String, and_, cast, func, literal, literal_column, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, load_only, selectinload

from app.cache import get_or_set, invalidate_dashboard
from app.db import get_db
from app.models import (
    Campaign,
    CampaignCompany,
    CampaignRun,
    Company,
    Contact,
    ContactType,
    FieldConfig,
    LeadActivity,
    Person,
    Role,
    RunStatus,
    SalesStatus,
    Suppression,
    User,
)
from app.schemas import (
    BulkActionRequest,
    BulkActionResult,
    ExportPreviewResponse,
    ImportResult,
    LeadCreate,
    LeadDetail,
    LeadPage,
    LeadSummary,
    LeadUpdate,
    Stats,
)
from app.security import get_current_user, require_role
from app.services.fields import get_default_export_fields, sanitize_field_selection
from app.services.normalize import InvalidURL, domain_of, is_company_domain, normalize_url
from app.services.pipeline import SuppressionList
from app.worker.tasks import enqueue_company

router = APIRouter(prefix="/api/leads", tags=["leads"])

SORTS: dict[str, Any] = {
    "score": Company.score.desc(),
    "-score": Company.score.asc(),
    "newest": Company.created_at.desc(),
    "oldest": Company.created_at.asc(),
    "name": Company.name.asc(),
    "updated": Company.updated_at.desc(),
}
MAX_IMPORT_ROWS = 5000
# Same definition as scoring: not a third party's email and not proven undeliverable.
USABLE_EMAIL = (
    or_(Contact.label.is_(None), Contact.label != "third_party"),
    or_(Contact.verified.is_(None), Contact.verified.is_(True)),
)
MAX_EXPORT_ROWS = 50_000

# Column subsets for the leads table (keeps response payloads small).
SUMMARY_COMPANY_COLS = (
    Company.id, Company.domain, Company.website_url, Company.name, Company.country, Company.city,
    Company.industry, Company.site_status, Company.score, Company.sales_status, Company.assigned_to_id,
    Company.last_crawled_at, Company.created_at, Company.source, Company.description, Company.address,
    Company.tech_stack, Company.opportunities,
)
SimpleContact = SimpleNamespace  # type/value/label/confidence/verified
SimplePerson = SimpleNamespace  # name/role


class LeadFilters:
    def __init__(
        self,
        q: Optional[str] = Query(None, max_length=200, description="Search name, domain, city, or contact"),
        country: Optional[str] = Query(None, max_length=2),
        industry: Optional[str] = None,
        source: Optional[str] = None,
        site_status: Optional[str] = None,
        sales_status: Optional[str] = None,
        min_score: int = Query(0, ge=0, le=100),
        has_email: Optional[bool] = None,
        has_phone: Optional[bool] = None,
        campaign_id: Optional[int] = None,
        assigned_to_id: Optional[int] = None,
        ids: Optional[str] = Query(None, description="Comma-separated lead IDs"),
    ):
        self.q, self.country, self.industry, self.source = q, country, industry, source
        self.site_status, self.sales_status, self.min_score = site_status, sales_status, min_score
        self.has_email, self.has_phone = has_email, has_phone
        self.campaign_id, self.assigned_to_id = campaign_id, assigned_to_id
        self.ids = ids

    def _parsed_ids(self) -> list[int]:
        if not self.ids:
            return []
        out: list[int] = []
        for part in self.ids.split(","):
            part = part.strip()
            if part.isdigit():
                out.append(int(part))
        return out

    def apply(self, stmt: Select) -> Select:
        if self.q:
            like = f"%{self.q.strip()}%"
            contact_match = select(Contact.id).where(Contact.company_id == Company.id, Contact.value.ilike(like)).exists()
            stmt = stmt.where(
                or_(
                    Company.name.ilike(like),
                    Company.domain.ilike(like),
                    Company.description.ilike(like),
                    Company.city.ilike(like),
                    contact_match,
                )
            )
        if self.country:
            stmt = stmt.where(Company.country == self.country.upper())
        if self.industry:
            stmt = stmt.where(Company.industry == self.industry)
        if self.source:
            stmt = stmt.where(Company.source == self.source)
        if self.site_status:
            stmt = stmt.where(Company.site_status == self.site_status)
        if self.sales_status:
            stmt = stmt.where(Company.sales_status == self.sales_status)
        if self.min_score:
            stmt = stmt.where(Company.score >= self.min_score)
        for flag, ctype in ((self.has_email, ContactType.email.value), (self.has_phone, ContactType.phone.value)):
            if flag is not None:
                sub = select(Contact.id).where(Contact.company_id == Company.id, Contact.type == ctype)
                if ctype == ContactType.email.value:
                    sub = sub.where(*USABLE_EMAIL)
                stmt = stmt.where(sub.exists() if flag else ~sub.exists())
        if self.campaign_id:
            stmt = stmt.where(select(CampaignCompany.company_id).where(
                CampaignCompany.company_id == Company.id, CampaignCompany.campaign_id == self.campaign_id).exists())
        if self.assigned_to_id:
            stmt = stmt.where(Company.assigned_to_id == self.assigned_to_id)
        parsed_ids = self._parsed_ids()
        if parsed_ids:
            stmt = stmt.where(Company.id.in_(parsed_ids))
        return stmt


def _visible_contacts(contacts: list[Contact], supp: SuppressionList) -> list[Contact]:
    return [c for c in contacts if not (c.type == ContactType.email.value and supp.email_blocked(c.value))]


def _primary(contacts: list[Contact], ctype: str) -> Optional[str]:
    cands = [c for c in contacts if c.type == ctype and c.label != "third_party" and c.verified is not False]
    if not cands:
        return None
    cands.sort(key=lambda c: (bool(c.verified), c.label == "generic", c.confidence), reverse=True)
    return cands[0].value


def _summary(comp: Company, supp: SuppressionList, contacts=None, people=None) -> LeadSummary:
    contacts = _visible_contacts(contacts if contacts is not None else comp.contacts, supp)
    people = people if people is not None else comp.people
    s = LeadSummary.model_validate(comp)
    s.primary_email = _primary(contacts, ContactType.email.value)
    s.primary_phone = _primary(contacts, ContactType.phone.value)
    s.email_verified = any(c.verified is True for c in contacts if c.type == ContactType.email.value)
    s.linkedin = next((c.value for c in contacts if c.type == ContactType.social.value and c.label == "linkedin"), None)
    s.facebook = next((c.value for c in contacts if c.type == ContactType.social.value and c.label == "facebook"), None)
    s.instagram = next((c.value for c in contacts if c.type == ContactType.social.value and c.label == "instagram"), None)
    s.contact_form = next((c.value for c in contacts if c.type == ContactType.form.value), None)
    if people:
        s.primary_person = people[0].name
        s.primary_role = people[0].role
    return s


@router.get("", response_model=LeadPage)
def list_leads(
    filters: LeadFilters = Depends(),
    sort: str = Query("score", pattern="^(" + "|".join(k.replace("-", r"\-") for k in SORTS) + ")$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> LeadPage:
    base = filters.apply(select(Company))
    # Window count returns the total in the same round trip as the page. A remote
    # database pays a full round trip per query, so this is a visible gain.
    stmt = (
        base.add_columns(func.count().over().label("__total"))
        # Only the columns the table needs: skipping notes/description/JSON blobs
        # halves the bytes Supabase sends for every page.
        .options(load_only(*SUMMARY_COMPANY_COLS))
        .order_by(SORTS[sort], Company.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = db.execute(stmt).all()
    total = rows[0][1] if rows else 0
    if not rows and page > 1:
        total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    companies = [row[0] for row in rows]
    supp = SuppressionList(db)
    if not companies:
        return LeadPage(items=[], total=total, page=page, page_size=page_size)

    ids = [c.id for c in companies]
    contacts_by: dict[int, list] = {cid: [] for cid in ids}
    people_by: dict[int, list] = {cid: [] for cid in ids}
    for kind, cid, ctype, value, label, confidence, verified, name, role in _load_relations(db, ids):
        if kind == "c":
            contacts_by[cid].append(
                SimpleContact(type=ctype, value=value, label=label, confidence=confidence, verified=verified)
            )
        else:
            people_by[cid].append(SimplePerson(name=name, role=role))

    return LeadPage(
        items=[_summary(c, supp, contacts_by[c.id], people_by[c.id]) for c in companies],
        total=total,
        page=page,
        page_size=page_size,
    )


def _load_relations(db: Session, ids: list[int]):
    """Contacts and people for the listed companies in ONE round trip.

    The NULL placeholders must carry the same SQL types as the contact columns
    (float for confidence, boolean for verified). PostgreSQL refuses a UNION of
    double precision and varchar, which made /api/leads fail with HTTP 500.
    """
    empty_str = cast(literal(None), String)
    empty_float = cast(literal(None), Float)
    empty_bool = cast(literal(None), Boolean)
    contacts = select(
        literal_column("'c'").label("kind"), Contact.company_id, Contact.type, Contact.value,
        Contact.label, Contact.confidence, Contact.verified, empty_str.label("name"), empty_str.label("role"),
    ).where(Contact.company_id.in_(ids))
    people = select(
        literal_column("'p'").label("kind"), Person.company_id,
        empty_str, empty_str, empty_str, empty_float, empty_bool,
        Person.name, Person.role,
    ).where(Person.company_id.in_(ids))
    return db.execute(contacts.union_all(people)).all()


STATS_TTL = 20.0
ACTIVE_RUN_STATUSES = (RunStatus.queued.value, RunStatus.discovering.value, RunStatus.processing.value)


def _scalar(stmt) -> Any:
    return stmt.scalar_subquery()


def _compute_stats(db: Session) -> Stats:
    """Two round trips instead of a dozen: all counters in one row, all groups in one union."""
    total_row = db.execute(
        select(
            _scalar(select(func.count(Company.id))).label("total_leads"),
            _scalar(select(func.count(Campaign.id))).label("total_campaigns"),
            _scalar(
                select(func.count(CampaignRun.id)).where(CampaignRun.status.in_(ACTIVE_RUN_STATUSES))
            ).label("active_runs"),
            _scalar(select(func.count(Company.id)).where(Company.score >= 60)).label("high_quality"),
            _scalar(select(func.coalesce(func.avg(Company.score), 0))).label("avg_score"),
            _scalar(
                select(func.count(func.distinct(Contact.company_id))).where(
                    Contact.type == ContactType.email.value, *USABLE_EMAIL
                )
            ).label("with_email"),
            _scalar(
                select(func.count(func.distinct(Contact.company_id))).where(
                    Contact.type == ContactType.phone.value
                )
            ).label("with_phone"),
            _scalar(
                select(func.count(func.distinct(Contact.company_id))).where(
                    Contact.type == ContactType.email.value,
                    Contact.verified.is_(True),
                    or_(Contact.label.is_(None), Contact.label != "third_party"),
                )
            ).label("verified_emails"),
        )
    ).one()

    def grouped(kind: str, col) -> Select:
        key = func.coalesce(col, "unknown")
        return select(
            literal_column(f"'{kind}'").label("kind"), key.label("key"), func.count().label("n")
        ).group_by(key)

    rows = db.execute(
        grouped("status", Company.sales_status).union_all(
            grouped("site", Company.site_status),
            grouped("source", Company.source),
            grouped("country", Company.country),
            grouped("industry", Company.industry),
        )
    ).all()
    buckets: dict[str, dict[str, int]] = {k: {} for k in ("status", "site", "source", "country", "industry")}
    for kind, key, count in rows:
        buckets[kind][str(key or "unknown")] = count

    by_country = dict(sorted(buckets["country"].items(), key=lambda kv: -kv[1])[:15])
    by_industry = dict(sorted(buckets["industry"].items(), key=lambda kv: -kv[1])[:10])
    by_source = dict(sorted(buckets["source"].items(), key=lambda kv: -kv[1]))
    return Stats(
        total_leads=total_row.total_leads or 0,
        with_email=total_row.with_email or 0,
        with_phone=total_row.with_phone or 0,
        avg_score=round(float(total_row.avg_score or 0), 1),
        by_status=buckets["status"],
        by_site_status=buckets["site"],
        by_country=by_country,
        by_industry=by_industry,
        by_source=by_source,
        verified_emails=total_row.verified_emails or 0,
        total_campaigns=total_row.total_campaigns or 0,
        high_quality=total_row.high_quality or 0,
        active_runs=total_row.active_runs or 0,
    )


@router.get("/stats", response_model=Stats)
def stats(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> Stats:
    return get_or_set("stats:global", STATS_TTL, lambda: _compute_stats(db))


# ----------------------------------------------------------------------------- export


def _safe_cell(v) -> str:
    """Neutralise spreadsheet formula injection (cells starting with = + - @)."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


LEGACY_EXPORT_COLUMNS = [
    "name", "domain", "website", "country", "city", "industry", "site_status", "score", "sales_status",
    "emails", "verified_emails", "phones", "linkedin", "facebook", "other_socials", "contact_form",
    "people", "address", "tech_stack", "opportunities", "description", "last_crawled_at",
]

EXPORT_EXTRACTORS: dict[str, tuple[str, Any]] = {
    "name": ("name", lambda c, cs: c.name or ""),
    "domain": ("domain", lambda c, cs: c.domain or ""),
    "website": ("website", lambda c, cs: c.final_url or c.website_url or ""),
    "country": ("country", lambda c, cs: c.country or ""),
    "city": ("city", lambda c, cs: c.city or ""),
    "industry": ("industry", lambda c, cs: c.industry or ""),
    "site_status": ("site_status", lambda c, cs: c.site_status or "unknown"),
    "score": ("score", lambda c, cs: c.score or 0),
    "sales_status": ("sales_status", lambda c, cs: c.sales_status or "new"),
    "email": ("email", lambda c, cs, ctx=None: "; ".join(cnt.value for cnt in cs if cnt.type == "email" and cnt.label != "third_party" and cnt.verified is not False)),
    "primary_email": ("primary_email", lambda c, cs, ctx=None: _primary(cs, ContactType.email.value) or ""),
    "emails": ("emails", lambda c, cs, ctx=None: "; ".join(cnt.value for cnt in cs if cnt.type == "email" and cnt.label != "third_party" and cnt.verified is not False)),
    "verified_emails": ("verified_emails", lambda c, cs, ctx=None: "; ".join(cnt.value for cnt in cs if cnt.type == "email" and cnt.verified is True)),
    "verification_status": ("verification_status", lambda c, cs, ctx=None: "Verified" if any(cnt.verified is True for cnt in cs if cnt.type == "email") else "Unverified"),
    "email_verified": ("email_verified", lambda c, cs, ctx=None: "Verified" if any(cnt.verified is True for cnt in cs if cnt.type == "email") else "Unverified"),
    "phone": ("phone", lambda c, cs, ctx=None: "; ".join(cnt.value for cnt in cs if cnt.type == "phone")),
    "primary_phone": ("primary_phone", lambda c, cs, ctx=None: _primary(cs, ContactType.phone.value) or ""),
    "phones": ("phones", lambda c, cs, ctx=None: "; ".join(cnt.value for cnt in cs if cnt.type == "phone")),
    "people": ("people", lambda c, cs, ctx=None: "; ".join(f"{p.name} ({p.role})" if p.role else p.name for p in c.people)),
    "primary_person": ("primary_person", lambda c, cs, ctx=None: c.people[0].name if c.people else ""),
    "job_title": ("job_title", lambda c, cs, ctx=None: "; ".join(p.role for p in c.people if p.role)),
    "primary_role": ("primary_role", lambda c, cs, ctx=None: (c.people[0].role or "") if c.people else ""),
    "linkedin": ("linkedin", lambda c, cs, ctx=None: next((cnt.value for cnt in cs if cnt.type == "social" and cnt.label == "linkedin"), "")),
    "facebook": ("facebook", lambda c, cs, ctx=None: next((cnt.value for cnt in cs if cnt.type == "social" and cnt.label == "facebook"), "")),
    "instagram": ("instagram", lambda c, cs, ctx=None: next((cnt.value for cnt in cs if cnt.type == "social" and cnt.label == "instagram"), "")),
    "other_socials": ("other_socials", lambda c, cs, ctx=None: "; ".join(v for k, v in {cnt.label: cnt.value for cnt in cs if cnt.type == "social"}.items() if k not in ("linkedin", "facebook"))),
    "contact_form": ("contact_form", lambda c, cs, ctx=None: next((cnt.value for cnt in cs if cnt.type == "form"), "")),
    "address": ("address", lambda c, cs, ctx=None: c.address or ""),
    "tech_stack": ("tech_stack", lambda c, cs, ctx=None: ", ".join(c.tech_stack or [])),
    "opportunities": ("opportunities", lambda c, cs, ctx=None: "; ".join(c.opportunities or [])),
    "description": ("description", lambda c, cs, ctx=None: c.description or ""),
    "source": ("source", lambda c, cs, ctx=None: c.source or ""),
    "assigned_to": ("assigned_to", lambda c, cs, ctx=None: (ctx or {}).get("users", {}).get(c.assigned_to_id, "")),
    "created_at": ("created_at", lambda c, cs, ctx=None: c.created_at.strftime("%Y-%m-%d %H:%M") if c.created_at else ""),
    "last_crawled_at": ("last_crawled_at", lambda c, cs, ctx=None: c.last_crawled_at.isoformat() if c.last_crawled_at else ""),
    "campaign_name": ("campaign_name", lambda c, cs, ctx=None: (ctx or {}).get("campaigns", {}).get(c.id, "")),
}


def _resolve_cols(fields: Optional[str]) -> list[str]:
    if fields and fields.strip():
        req = [f.strip() for f in fields.split(",") if f.strip()]
        valid = [f for f in req if f in EXPORT_EXTRACTORS]
        if valid:
            return valid
    return LEGACY_EXPORT_COLUMNS


def _export_context(db: Session) -> dict[str, dict]:
    users = {u.id: (u.full_name or u.email) for u in db.scalars(select(User)).all()}
    camp_rows = db.execute(
        select(CampaignCompany.company_id, Campaign.name)
        .join(Campaign, Campaign.id == CampaignCompany.campaign_id)
    ).all()
    campaigns: dict[int, list[str]] = {}
    for cid, cname in camp_rows:
        campaigns.setdefault(cid, [])
        if cname and cname not in campaigns[cid]:
            campaigns[cid].append(cname)
    return {
        "users": users,
        "campaigns": {cid: ", ".join(names) for cid, names in campaigns.items()},
    }


def _export_rows(db: Session, filters: LeadFilters, cols: list[str] | None = None, limit: int = MAX_EXPORT_ROWS):
    columns = cols or LEGACY_EXPORT_COLUMNS
    supp = SuppressionList(db)
    ctx = _export_context(db)
    stmt = filters.apply(select(Company)).options(selectinload(Company.contacts), selectinload(Company.people))
    stmt = stmt.where(Company.sales_status != SalesStatus.do_not_contact.value)
    for comp in db.scalars(stmt.order_by(Company.score.desc()).limit(limit)):
        if supp.domain_blocked(comp.domain):
            continue
        cs = _visible_contacts(comp.contacts, supp)
        row = []
        for col in columns:
            if col in EXPORT_EXTRACTORS:
                extractor = EXPORT_EXTRACTORS[col][1]
                try:
                    row.append(extractor(comp, cs, ctx))
                except TypeError:
                    row.append(extractor(comp, cs))
            else:
                row.append(getattr(comp, col, "") or "")
        yield row


@router.get("/export/preview", response_model=ExportPreviewResponse)
def export_preview(
    fields: Optional[str] = Query(None, description="Comma-separated list of field IDs to export"),
    filters: LeadFilters = Depends(),
    db: Session = Depends(get_db),
    _: User = Depends(require_role(Role.sales)),
) -> ExportPreviewResponse:
    cols = _resolve_cols(fields)
    headers = [EXPORT_EXTRACTORS.get(c, (c,))[0] for c in cols]
    stmt = filters.apply(select(Company))
    stmt = stmt.where(Company.sales_status != SalesStatus.do_not_contact.value)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    preview_rows = list(_export_rows(db, filters, cols=cols, limit=5))
    return ExportPreviewResponse(
        headers=headers,
        columns=cols,
        total_matching=total,
        preview_rows=preview_rows,
    )


@router.get("/export")
def export_leads(
    fmt: str = Query("csv", pattern="^(csv|xlsx)$"),
    fields: Optional[str] = Query(None, description="Comma-separated list of field IDs to export"),
    filters: LeadFilters = Depends(),
    db: Session = Depends(get_db),
    _: User = Depends(require_role(Role.sales)),
) -> StreamingResponse:
    cols = _resolve_cols(fields)
    headers = [EXPORT_EXTRACTORS.get(c, (c,))[0] for c in cols]
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(headers)
        for row in _export_rows(db, filters, cols=cols):
            w.writerow([_safe_cell(v) for v in row])
        data = io.BytesIO(("﻿" + buf.getvalue()).encode("utf-8"))  # BOM so Excel opens UTF-8 correctly
        media, ext = "text/csv; charset=utf-8", "csv"
    else:
        wb = Workbook(write_only=True)
        ws = wb.create_sheet("Leads")
        header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        styled_headers = []
        for h in headers:
            cell = WriteOnlyCell(ws, value=h)
            cell.fill = header_fill
            cell.font = header_font
            styled_headers.append(cell)
        ws.append(styled_headers)
        for row in _export_rows(db, filters, cols=cols):
            ws.append([_safe_cell(v) if not isinstance(v, int) else v for v in row])
        data = io.BytesIO()
        wb.save(data)
        data.seek(0)
        media, ext = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"
    return StreamingResponse(data, media_type=media,
                             headers={"Content-Disposition": f'attachment; filename="leads-{stamp}.{ext}"'})


@router.post("/bulk-action", response_model=BulkActionResult)
def bulk_action(
    body: BulkActionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_role(Role.sales)),
) -> BulkActionResult:
    if not body.lead_ids:
        raise HTTPException(status_code=400, detail="No lead IDs provided")
    comps = db.scalars(select(Company).where(Company.id.in_(body.lead_ids))).all()
    count = len(comps)
    if body.action == "status":
        if not body.sales_status:
            raise HTTPException(status_code=400, detail="sales_status is required for status action")
        for c in comps:
            old_val = c.sales_status
            c.sales_status = body.sales_status.value
            db.add(LeadActivity(company_id=c.id, user_id=user.id, action="status_changed",
                                from_value=str(old_val), to_value=body.sales_status.value))
        db.commit()
        invalidate_dashboard()
        return BulkActionResult(affected=count, action="status", message=f"Updated status for {count} lead(s)")
    elif body.action == "assign":
        if body.assigned_to_id is not None and db.get(User, body.assigned_to_id) is None:
            raise HTTPException(status_code=422, detail="Assigned user does not exist")
        for c in comps:
            old_val = c.assigned_to_id
            c.assigned_to_id = body.assigned_to_id
            db.add(LeadActivity(company_id=c.id, user_id=user.id, action="assigned",
                                from_value=str(old_val) if old_val else None,
                                to_value=str(body.assigned_to_id) if body.assigned_to_id else None))
        db.commit()
        invalidate_dashboard()
        return BulkActionResult(affected=count, action="assign", message=f"Assigned {count} lead(s)")
    elif body.action == "delete":
        if user.role != Role.admin.value:
            raise HTTPException(status_code=403, detail="Only administrators can delete leads in bulk")
        for c in comps:
            db.delete(c)
        db.commit()
        invalidate_dashboard()
        return BulkActionResult(affected=count, action="delete", message=f"Deleted {count} lead(s)")
    else:
        raise HTTPException(status_code=400, detail=f"Unknown bulk action '{body.action}'")



# ----------------------------------------------------------------------------- import / create


@router.post("/import", response_model=ImportResult)
async def import_leads(
    file: UploadFile = File(...),
    campaign_id: Optional[int] = Query(None),
    crawl: bool = Query(True),
    db: Session = Depends(get_db),
    _: User = Depends(require_role(Role.sales)),
) -> ImportResult:
    raw = await file.read(5_000_001)
    if len(raw) > 5_000_000:
        raise HTTPException(status_code=413, detail="File too large (max 5 MB)")
    text = raw.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV has no header row")
    cols = {c.lower().strip(): c for c in reader.fieldnames if c}
    url_col = next((cols[k] for k in ("website", "url", "domain", "site", "homepage") if k in cols), None)
    if url_col is None:
        raise HTTPException(status_code=400, detail="CSV needs a 'website', 'url' or 'domain' column")
    name_col, country_col = cols.get("name") or cols.get("company"), cols.get("country")

    supp = SuppressionList(db)
    res = ImportResult(received=0, created=0, skipped=0, errors=[])
    new_ids: list[int] = []
    for i, row in enumerate(reader, start=2):
        if res.received >= MAX_IMPORT_ROWS:
            res.errors.append(f"stopped after {MAX_IMPORT_ROWS} rows")
            break
        res.received += 1
        try:
            url = normalize_url(row.get(url_col) or "")
            d = domain_of(url)
        except (InvalidURL, ValueError):
            res.skipped += 1
            if len(res.errors) < 50:
                res.errors.append(f"row {i}: invalid website")
            continue
        if not is_company_domain(d) or supp.domain_blocked(d):
            res.skipped += 1
            continue
        comp = db.scalar(select(Company).where(Company.domain == d))
        if comp is None:
            country = (row.get(country_col) or "").strip().upper() if country_col else ""
            comp = Company(domain=d, website_url=url, source="csv",
                           name=(row.get(name_col) or "").strip()[:255] or None if name_col else None,
                           country=country if len(country) == 2 and country.isalpha() else None)
            db.add(comp)
            db.flush()
            res.created += 1
            new_ids.append(comp.id)
        else:
            res.skipped += 1
        if campaign_id and db.get(CampaignCompany, (campaign_id, comp.id)) is None:
            db.add(CampaignCompany(campaign_id=campaign_id, company_id=comp.id))
    db.commit()
    invalidate_dashboard()
    if crawl:
        for cid in new_ids:
            enqueue_company(cid)
    return res


@router.post("", response_model=LeadDetail, status_code=201)
def create_lead(body: LeadCreate, db: Session = Depends(get_db), user: User = Depends(require_role(Role.sales))) -> LeadDetail:
    try:
        url = normalize_url(body.website)
        d = domain_of(url)
    except (InvalidURL, ValueError) as e:
        raise HTTPException(status_code=422, detail=f"Invalid website: {e}") from None
    if not is_company_domain(d):
        raise HTTPException(status_code=422, detail="That looks like a social/marketplace site, not a company website")
    if SuppressionList(db).domain_blocked(d):
        raise HTTPException(status_code=409, detail="This domain is on the suppression (opt-out) list")
    if db.scalar(select(Company).where(Company.domain == d)):
        raise HTTPException(status_code=409, detail="Lead with this domain already exists")
    country = (body.country or "").upper()
    comp = Company(domain=d, website_url=url, name=body.name, source="manual",
                   country=country if len(country) == 2 else None)
    db.add(comp)
    db.flush()
    db.add(LeadActivity(company_id=comp.id, user_id=user.id, action="created"))
    db.commit()
    invalidate_dashboard()
    enqueue_company(comp.id)
    return get_lead(comp.id, db, user)


# ----------------------------------------------------------------------------- single lead


def _load(db: Session, lead_id: int) -> Company:
    comp = db.scalar(select(Company).where(Company.id == lead_id).options(
        selectinload(Company.contacts), selectinload(Company.people), selectinload(Company.activities)))
    if comp is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    return comp


@router.get("/{lead_id}", response_model=LeadDetail)
def get_lead(lead_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> LeadDetail:
    db.expire_all()
    comp = _load(db, lead_id)
    supp = SuppressionList(db)
    d = LeadDetail.model_validate(comp)
    visible = _visible_contacts(comp.contacts, supp)
    d.contacts = [c for c in d.contacts if any(v.id == c.id for v in visible)]
    d.primary_email = _primary(visible, ContactType.email.value)
    d.primary_phone = _primary(visible, ContactType.phone.value)
    return d


@router.patch("/{lead_id}", response_model=LeadDetail)
def update_lead(lead_id: int, body: LeadUpdate, db: Session = Depends(get_db),
                user: User = Depends(require_role(Role.sales))) -> LeadDetail:
    comp = _load(db, lead_id)
    data = body.model_dump(exclude_unset=True)
    if "assigned_to_id" in data and data["assigned_to_id"] is not None and db.get(User, data["assigned_to_id"]) is None:
        raise HTTPException(status_code=422, detail="assigned user does not exist")
    for field, value in data.items():
        old = getattr(comp, field)
        new = value.value if hasattr(value, "value") else value
        if old == new:
            continue
        setattr(comp, field, new)
        action = {"sales_status": "status_changed", "assigned_to_id": "assigned", "notes": "note_updated"}.get(field, "edited")
        db.add(LeadActivity(company_id=comp.id, user_id=user.id, action=action,
                            from_value=None if field == "notes" else (str(old) if old is not None else None),
                            to_value=None if field == "notes" else (str(new) if new is not None else None),
                            note=new if field == "notes" else None))
    db.commit()
    invalidate_dashboard()
    return get_lead(lead_id, db, user)


@router.post("/{lead_id}/recrawl", status_code=202)
def recrawl(lead_id: int, db: Session = Depends(get_db), _: User = Depends(require_role(Role.sales))) -> dict:
    comp = db.get(Company, lead_id)
    if comp is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    enqueue_company(comp.id)
    return {"status": "queued"}


@router.delete("/{lead_id}", status_code=204)
def delete_lead(lead_id: int, suppress: bool = Query(False, description="Also add the domain to the opt-out list"),
                db: Session = Depends(get_db), _: User = Depends(require_role(Role.admin))) -> None:
    """Erase a lead and all its data (GDPR right to erasure)."""
    comp = db.get(Company, lead_id)
    if comp is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    if suppress and db.scalar(select(Suppression).where(Suppression.value == comp.domain)) is None:
        db.add(Suppression(kind="domain", value=comp.domain, reason="erased on request"))
    db.delete(comp)
    db.commit()
    invalidate_dashboard()
