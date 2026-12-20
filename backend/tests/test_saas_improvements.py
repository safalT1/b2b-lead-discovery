"""Tests for SaaS analytics, selected-ID export, Wikidata source, and bug fixes."""
from __future__ import annotations

import csv
import io

import httpx

from app.models import Campaign, CampaignCompany, CampaignRun, Company, Contact, LeadActivity
from app.services.discovery.base import DiscoveredCompany, Target
from app.services.discovery.sources import WikidataSource
from app.services.pipeline import SuppressionList, upsert_discovered


def test_dashboard_analytics_endpoint(client, admin, db):
    c = Campaign(name="Kathmandu SaaS", country="NP", sources=["manual"], seed_urls=["acme-soft.com.np"])
    db.add(c)
    db.flush()
    comp = Company(
        domain="acme-soft.com.np",
        website_url="https://acme-soft.com.np/",
        name="Acme Soft",
        score=82,
        site_status="live",
        tech_stack=["WordPress", "Cloudflare"],
        opportunities=["Outdated jQuery"],
    )
    db.add(comp)
    db.flush()
    db.add(CampaignCompany(campaign_id=c.id, company_id=comp.id))
    db.add(LeadActivity(company_id=comp.id, action="status_changed", from_value="new", to_value="contacted"))
    db.commit()

    r = client.get("/api/analytics/dashboard?days=14", headers=admin)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["stats"]["total_leads"] == 1
    assert data["stats"]["high_quality"] == 1
    assert len(data["daily_trend"]) == 14
    assert data["score_buckets"]["80-100"] == 1
    assert data["top_tech_stack"][0]["name"] in ("WordPress", "Cloudflare")
    assert len(data["recent_activities"]) == 1
    assert data["recent_activities"][0]["company_name"] == "Acme Soft"


def test_export_selected_ids_and_campaign_assigned_columns(client, admin, db):
    me = client.get("/api/auth/me", headers=admin).json()
    camp = Campaign(name="Q4 Outreach", country="NP", sources=["manual"], seed_urls=["a.com"])
    db.add(camp)
    db.flush()

    c1 = Company(
        domain="one.com",
        website_url="https://one.com/",
        name="One Corp",
        score=90,
        assigned_to_id=me["id"],
    )
    c2 = Company(domain="two.com", website_url="https://two.com/", name="Two Corp", score=80)
    db.add_all([c1, c2])
    db.flush()
    db.add(CampaignCompany(campaign_id=camp.id, company_id=c1.id))
    db.add(Contact(company_id=c1.id, type="email", value="hi@one.com", confidence=0.9, verified=True))
    db.commit()

    # Preview filtered by ids
    prev = client.get(
        f"/api/leads/export/preview?ids={c1.id}&fields=name,primary_email,assigned_to,campaign_name",
        headers=admin,
    )
    assert prev.status_code == 200, prev.text
    pdata = prev.json()
    assert pdata["total_matching"] == 1
    assert len(pdata["preview_rows"]) == 1
    assert pdata["preview_rows"][0][0] == "One Corp"
    assert pdata["preview_rows"][0][1] == "hi@one.com"
    assert pdata["preview_rows"][0][2] == "Administrator"
    assert pdata["preview_rows"][0][3] == "Q4 Outreach"

    # CSV filtered by ids
    exp = client.get(f"/api/leads/export?fmt=csv&ids={c1.id}&fields=name,campaign_name", headers=admin)
    assert exp.status_code == 200
    rows = list(csv.reader(io.StringIO(exp.content.decode("utf-8-sig"))))
    assert len(rows) == 2
    assert rows[1] == ["One Corp", "Q4 Outreach"]


def test_search_query_matches_city_and_contact_email(client, admin, db):
    c = Company(domain="himalaya.np", website_url="https://himalaya.np/", name="Himalaya Co", city="Pokhara", score=50)
    db.add(c)
    db.flush()
    db.add(Contact(company_id=c.id, type="email", value="founder@himalaya.np", confidence=0.9))
    db.commit()

    assert client.get("/api/leads?q=Pokhara", headers=admin).json()["total"] == 1
    assert client.get("/api/leads?q=founder@himalaya", headers=admin).json()["total"] == 1


def test_wikidata_discovery_source():
    def handler(req: httpx.Request):
        assert "query.wikidata.org" in req.url.host
        return httpx.Response(
            200,
            json={
                "results": {
                    "bindings": [
                        {
                            "item": {"value": "http://www.wikidata.org/entity/Q12345"},
                            "itemLabel": {"value": "Gurkha Tech"},
                            "website": {"value": "https://gurkhatech.com.np"},
                            "hqLabel": {"value": "Kathmandu"},
                        }
                    ]
                }
            },
        )

    target = Target(
        name="Wiki test",
        keywords=["tech"],
        country="NP",
        city="Kathmandu",
        industry="IT & Software",
        max_results=10,
        seed_urls=[],
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        out = WikidataSource().discover(target, c)
    assert len(out) == 1
    assert out[0].name == "Gurkha Tech"
    assert out[0].website == "https://gurkhatech.com.np"
    assert out[0].source_ref == "Q12345"


def test_upsert_discovered_deduplicates_within_batch(db):
    camp = Campaign(name="Dup test", sources=["manual"], seed_urls=["dup.com"])
    db.add(camp)
    db.flush()
    run = CampaignRun(campaign_id=camp.id, status="discovering")
    db.add(run)
    db.flush()

    items = [
        DiscoveredCompany(website="https://dup.com", source="osm", name="Dup One"),
        DiscoveredCompany(website="https://www.dup.com/about", source="wikidata", name="Dup Duplicate"),
    ]
    ids = upsert_discovered(db, run, items, SuppressionList(db), campaign=camp)
    assert len(ids) == 1
    assert run.new_companies == 1
    assert db.query(Company).filter_by(domain="dup.com").count() == 1
