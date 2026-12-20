"""Tests for dynamic field configuration, field-aware extraction, preview, and export."""
from __future__ import annotations

import csv
import io
from openpyxl import load_workbook

from app.models import Company, Contact, Person


def test_field_settings_crud(client, admin):
    # 1. Get default settings
    r = client.get("/api/settings/fields", headers=admin)
    assert r.status_code == 200
    data = r.json()
    assert "collection_fields" in data
    assert "display_fields" in data
    assert "export_fields" in data
    assert "name" in data["collection_fields"]
    assert "website" in data["collection_fields"]
    assert len(data["definitions"]) >= 15

    # 2. Update field settings (e.g. disable phone in collection and table)
    new_coll = [f for f in data["collection_fields"] if f != "phone"]
    new_disp = [f for f in data["display_fields"] if f not in ("phone", "city")]
    r = client.put(
        "/api/settings/fields",
        headers=admin,
        json={"collection_fields": new_coll, "display_fields": new_disp},
    )
    assert r.status_code == 200
    updated = r.json()
    assert "phone" not in updated["collection_fields"]
    assert "phone" not in updated["display_fields"]
    assert "name" in updated["collection_fields"], "Required field must stay enabled"
    assert "website" in updated["collection_fields"], "Required field must stay enabled"

    # Verify persistence on subsequent GET
    r = client.get("/api/settings/fields", headers=admin)
    assert r.status_code == 200
    persisted = r.json()
    assert "phone" not in persisted["collection_fields"]
    assert "phone" not in persisted["display_fields"]

    # 3. Reset to defaults
    r = client.post("/api/settings/fields/reset", headers=admin)
    assert r.status_code == 200
    reset = r.json()
    assert "phone" in reset["collection_fields"]
    assert "phone" in reset["display_fields"]


def test_sources_overview(client, admin):
    r = client.get("/api/settings/sources", headers=admin)
    assert r.status_code == 200
    sources = r.json()
    assert len(sources) >= 4
    source_ids = {s["id"] for s in sources}
    assert {"osm", "manual", "google_places", "geoapify"}.issubset(source_ids)
    osm = next(s for s in sources if s["id"] == "osm")
    assert osm["requires_api_key"] is False
    assert osm["cost"] == "Free"


def test_campaign_with_field_config(client, admin):
    # Create a campaign with explicit field configuration
    payload = {
        "name": "Custom Fields Campaign",
        "country": "NP",
        "city": "Kathmandu",
        "industry": "IT & Software",
        "sources": ["osm"],
        "max_companies": 25,
        "field_config": {
            "collection_fields": ["name", "website", "email", "industry"],
            "display_fields": ["name", "website", "email"],
        },
    }
    r = client.post("/api/campaigns", headers=admin, json=payload)
    assert r.status_code == 201
    camp = r.json()
    assert camp["field_config"] is not None
    assert "collection_fields" in camp["field_config"]
    assert "email" in camp["field_config"]["collection_fields"]


def test_export_preview_and_custom_columns(client, admin, db):
    # Seed leads
    c1 = Company(domain="alpha.com", website_url="https://alpha.com", name="Alpha Corp", score=80, city="Kathmandu", country="NP")
    c2 = Company(domain="beta.com", website_url="https://beta.com", name="Beta LLC", score=65, city="Pokhara", country="NP")
    db.add_all([c1, c2])
    db.commit()
    db.refresh(c1)
    db.add(Contact(company_id=c1.id, type="email", value="info@alpha.com", confidence=0.9, verified=True))
    db.add(Contact(company_id=c1.id, type="phone", value="+977-1-4444444", confidence=0.9))
    db.add(Person(company_id=c1.id, name="Ram Shrestha", role="CEO"))
    db.commit()

    # 1. Test export preview
    r = client.get("/api/leads/export/preview?fields=name,website,email,people", headers=admin)
    assert r.status_code == 200
    prev = r.json()
    assert prev["columns"] == ["name", "website", "email", "people"]
    assert prev["total_matching"] >= 2
    assert len(prev["preview_rows"]) >= 2
    row0 = prev["preview_rows"][0]
    assert len(row0) == 4

    # 2. Test CSV download with custom fields
    r = client.get("/api/leads/export?fmt=csv&fields=name,website,email", headers=admin)
    assert r.status_code == 200
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    header = rows[0]
    assert header == ["name", "website", "email"]
    assert len(rows) >= 3

    # 3. Test XLSX download with custom fields
    r = client.get("/api/leads/export?fmt=xlsx&fields=name,city,country", headers=admin)
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    ws = wb.active
    assert ws.cell(1, 1).value == "name"
    assert ws.cell(1, 2).value == "city"
    assert ws.cell(1, 3).value == "country"


def test_bulk_action(client, admin, db):
    c1 = Company(domain="bulk1.com", website_url="https://bulk1.com", name="Bulk 1", score=50, sales_status="new")
    c2 = Company(domain="bulk2.com", website_url="https://bulk2.com", name="Bulk 2", score=55, sales_status="new")
    db.add_all([c1, c2])
    db.commit()
    db.refresh(c1)
    db.refresh(c2)

    # Status update
    r = client.post(
        "/api/leads/bulk-action",
        headers=admin,
        json={"lead_ids": [c1.id, c2.id], "action": "status", "sales_status": "contacted"},
    )
    assert r.status_code == 200
    assert r.json()["affected"] == 2

    db.refresh(c1)
    db.refresh(c2)
    assert c1.sales_status == "contacted"
    assert c2.sales_status == "contacted"
