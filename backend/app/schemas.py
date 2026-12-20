"""Pydantic request/response schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from croniter import croniter
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models import Role, SalesStatus

SOURCE_NAMES = {"manual", "osm", "wikidata", "google_places", "geoapify"}


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ----------------------------------------------------------------------------- auth / users


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = ""
    password: str = Field(min_length=8, max_length=128)
    role: Role = Role.sales


class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)
    role: Optional[Role] = None
    is_active: Optional[bool] = None


class UserOut(ORM):
    id: int
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: Optional[datetime] = None


# ----------------------------------------------------------------------------- campaigns


class CampaignBase(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    country: Optional[str] = Field(default=None, description="ISO-3166 alpha-2, e.g. NP, US, DE")
    city: Optional[str] = Field(default=None, max_length=120)
    industry: Optional[str] = Field(default=None, max_length=80)
    keywords: list[str] = Field(default_factory=list, max_length=20)
    sources: list[str] = Field(default_factory=lambda: ["osm"])
    seed_urls: list[str] = Field(default_factory=list, max_length=5000)
    max_companies: int = Field(default=100, ge=1, le=5000)
    schedule_cron: Optional[str] = Field(default=None, description="e.g. '0 2 * * *' = every night at 02:00 UTC")
    field_config: Optional[dict[str, Any]] = None
    is_active: bool = True

    @field_validator("country")
    @classmethod
    def _country(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        v = v.strip().upper()
        if len(v) != 2 or not v.isalpha():
            raise ValueError("country must be a 2-letter ISO code, e.g. NP")
        return v

    @field_validator("sources")
    @classmethod
    def _sources(cls, v: list[str]) -> list[str]:
        bad = set(v) - SOURCE_NAMES
        if bad:
            raise ValueError(f"unknown sources: {sorted(bad)}; allowed: {sorted(SOURCE_NAMES)}")
        if not v:
            raise ValueError("at least one source is required")
        return list(dict.fromkeys(v))

    @field_validator("keywords")
    @classmethod
    def _kw(cls, v: list[str]) -> list[str]:
        return [k.strip()[:60] for k in v if k and k.strip()]

    @field_validator("schedule_cron")
    @classmethod
    def _cron(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        if not croniter.is_valid(v.strip()):
            raise ValueError("invalid cron expression")
        return v.strip()


class CampaignCreate(CampaignBase):
    pass


class CampaignUpdate(BaseModel):
    name: Optional[str] = None
    country: Optional[str] = None
    city: Optional[str] = None
    industry: Optional[str] = None
    keywords: Optional[list[str]] = None
    sources: Optional[list[str]] = None
    seed_urls: Optional[list[str]] = None
    max_companies: Optional[int] = Field(default=None, ge=1, le=5000)
    schedule_cron: Optional[str] = None
    field_config: Optional[dict[str, Any]] = None
    is_active: Optional[bool] = None


class RunOut(ORM):
    id: int
    campaign_id: int
    status: str
    trigger: str
    discovered: int
    new_companies: int
    total: int
    processed: int
    failed: int
    error: Optional[str]
    started_at: datetime
    finished_at: Optional[datetime]


class CampaignOut(ORM):
    id: int
    name: str
    country: Optional[str]
    city: Optional[str]
    industry: Optional[str]
    keywords: list[str]
    sources: list[str]
    seed_urls: list[str]
    max_companies: int
    schedule_cron: Optional[str]
    field_config: Optional[dict[str, Any]] = None
    is_active: bool
    last_run_at: Optional[datetime]
    next_run_at: Optional[datetime]
    created_at: datetime
    lead_count: int = 0
    latest_run: Optional[RunOut] = None


# ----------------------------------------------------------------------------- leads


class ContactOut(ORM):
    id: int
    type: str
    value: str
    label: Optional[str]
    source_url: Optional[str]
    confidence: float
    verified: Optional[bool]
    verification_note: Optional[str]


class PersonOut(ORM):
    id: int
    name: str
    role: Optional[str]
    source_url: Optional[str]


class ActivityOut(ORM):
    id: int
    user_id: Optional[int]
    action: str
    from_value: Optional[str]
    to_value: Optional[str]
    note: Optional[str]
    created_at: datetime


class LeadSummary(ORM):
    id: int
    domain: str
    website_url: str
    name: Optional[str]
    country: Optional[str]
    city: Optional[str]
    industry: Optional[str]
    site_status: str
    score: int
    sales_status: str
    assigned_to_id: Optional[int]
    primary_email: Optional[str] = None
    primary_phone: Optional[str] = None
    last_crawled_at: Optional[datetime]
    created_at: datetime
    source: Optional[str] = None
    description: Optional[str] = None
    address: Optional[str] = None
    tech_stack: Optional[list[str]] = None
    opportunities: Optional[list[str]] = None
    primary_person: Optional[str] = None
    primary_role: Optional[str] = None
    linkedin: Optional[str] = None
    facebook: Optional[str] = None
    instagram: Optional[str] = None
    contact_form: Optional[str] = None
    email_verified: Optional[bool] = None


class LeadDetail(LeadSummary):
    final_url: Optional[str]
    address: Optional[str]
    description: Optional[str]
    language: Optional[str]
    http_status: Optional[int]
    has_ssl: Optional[bool]
    response_time_ms: Optional[int]
    business_status: Optional[str]
    tech_stack: list[str]
    opportunities: list[str]
    score_breakdown: dict
    notes: Optional[str]
    source: Optional[str]
    crawl_error: Optional[str]
    contacts: list[ContactOut]
    people: list[PersonOut]
    activities: list[ActivityOut]


class LeadPage(BaseModel):
    items: list[LeadSummary]
    total: int
    page: int
    page_size: int


class LeadUpdate(BaseModel):
    sales_status: Optional[SalesStatus] = None
    assigned_to_id: Optional[int] = None
    notes: Optional[str] = Field(default=None, max_length=10_000)
    name: Optional[str] = Field(default=None, max_length=255)
    industry: Optional[str] = Field(default=None, max_length=80)


class LeadCreate(BaseModel):
    website: str = Field(min_length=3, max_length=500)
    name: Optional[str] = None
    country: Optional[str] = None


class ImportResult(BaseModel):
    received: int
    created: int
    skipped: int
    errors: list[str]


# ----------------------------------------------------------------------------- suppression


class SuppressionCreate(BaseModel):
    value: str = Field(min_length=3, max_length=255)
    reason: Optional[str] = Field(default=None, max_length=255)


class SuppressionOut(ORM):
    id: int
    kind: str
    value: str
    reason: Optional[str]
    created_at: datetime


class Stats(BaseModel):
    total_leads: int
    with_email: int
    with_phone: int
    avg_score: float
    by_status: dict[str, int]
    by_site_status: dict[str, int]
    by_country: dict[str, int]
    active_runs: int
    high_quality: int = 0
    by_industry: dict[str, int] = Field(default_factory=dict)
    by_source: dict[str, int] = Field(default_factory=dict)
    verified_emails: int = 0
    total_campaigns: int = 0


class DailyTrendPoint(BaseModel):
    date: str
    leads_added: int
    runs_completed: int


class ActiveRunSummary(BaseModel):
    id: int
    campaign_id: int
    campaign_name: str
    status: str
    discovered: int
    new_companies: int
    total: int
    processed: int
    failed: int
    started_at: datetime


class RecentActivityItem(BaseModel):
    id: int
    company_id: int
    company_name: str
    company_domain: str
    user_name: Optional[str] = None
    action: str
    from_value: Optional[str] = None
    to_value: Optional[str] = None
    note: Optional[str] = None
    created_at: datetime


class DashboardAnalytics(BaseModel):
    stats: Stats
    daily_trend: list[DailyTrendPoint]
    score_buckets: dict[str, int]
    top_tech_stack: list[dict[str, Any]]
    top_opportunities: list[dict[str, Any]]
    active_runs: list[ActiveRunSummary]
    recent_activities: list[RecentActivityItem]


# ----------------------------------------------------------------------------- field configuration & settings


class FieldDefinitionOut(BaseModel):
    id: str
    label: str
    category: str
    category_label: str
    description: str
    required: bool
    default_collection: bool
    default_display: bool
    default_export: bool
    stage: str
    supported_sources: dict[str, str]
    crawl_fallback: bool


class FieldConfigIn(BaseModel):
    collection_fields: Optional[list[str]] = None
    display_fields: Optional[list[str]] = None
    export_fields: Optional[list[str]] = None


class FieldConfigOut(BaseModel):
    collection_fields: list[str]
    display_fields: list[str]
    export_fields: list[str]
    definitions: list[FieldDefinitionOut]


class ExportPreviewRequest(BaseModel):
    fields: Optional[list[str]] = None
    fmt: str = "csv"


class ExportPreviewResponse(BaseModel):
    headers: list[str]
    columns: list[str]
    total_matching: int
    preview_rows: list[list[Any]]


class BulkActionRequest(BaseModel):
    lead_ids: list[int]
    action: str  # "status" | "assign" | "delete"
    sales_status: Optional[SalesStatus] = None
    assigned_to_id: Optional[int] = None


class BulkActionResult(BaseModel):
    affected: int
    action: str
    message: str

