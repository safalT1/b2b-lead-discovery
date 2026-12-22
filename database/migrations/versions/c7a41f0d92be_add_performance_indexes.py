"""add performance indexes for dashboard, leads and campaign queries

Index-only migration: no table, column or row is changed, so existing data stays
as it is. ``CREATE INDEX IF NOT EXISTS`` keeps it safe to re-run and works on both
PostgreSQL (Supabase) and SQLite.

Revision ID: c7a41f0d92be
Revises: b12e87a931c4
Create Date: 2026-12-22 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c7a41f0d92be'
down_revision: Union[str, Sequence[str], None] = 'b12e87a931c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEXES: list[tuple[str, str, str]] = [
    # (index name, table, column list)
    # Leads directory: default sort by score, filters on stage/health/source/date.
    ("ix_companies_created_at", "companies", "created_at"),
    ("ix_companies_source", "companies", "source"),
    ("ix_companies_assigned_to_id", "companies", "assigned_to_id"),
    ("ix_companies_sales_status_score", "companies", "sales_status, score"),
    ("ix_companies_site_status_score", "companies", "site_status, score"),
    ("ix_companies_country_industry", "companies", "country, industry"),
    # Contact coverage counters and has_email / has_phone filters.
    ("ix_contacts_company_id_type", "contacts", "company_id, type"),
    ("ix_contacts_type_verified", "contacts", "type, verified"),
    # Campaign lead counts and "leads of this campaign" filter.
    ("ix_campaign_companies_company_id", "campaign_companies", "company_id"),
    # Active-run lookups and latest-run-per-campaign query.
    ("ix_campaign_runs_status", "campaign_runs", "status"),
    ("ix_campaign_runs_status_finished_at", "campaign_runs", "status, finished_at"),
    ("ix_campaign_runs_campaign_id_id", "campaign_runs", "campaign_id, id"),
    # Dashboard daily trend of completed runs uses finished_at.
    ("ix_campaign_runs_finished_at", "campaign_runs", "finished_at"),
    # Recent activity feed.
    ("ix_lead_activities_created_at", "lead_activities", "created_at"),
]


def upgrade() -> None:
    for name, table, columns in INDEXES:
        op.execute(f'CREATE INDEX IF NOT EXISTS {name} ON {table} ({columns})')


def downgrade() -> None:
    for name, _table, _columns in INDEXES:
        op.execute(f'DROP INDEX IF EXISTS {name}')
