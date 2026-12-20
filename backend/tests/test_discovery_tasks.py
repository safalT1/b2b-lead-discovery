import json
from datetime import datetime, timedelta, timezone

import httpx

from app.services.discovery.base import DiscoveredCompany, Target, dedupe
from app.services.discovery.sources import GooglePlacesSource, OSMSource, run_discovery

T = Target(name="t", keywords=["software"], country="NP", city="Kathmandu", industry="IT & Software",
           max_results=10, seed_urls=[])


def test_dedupe():
    items = [
        DiscoveredCompany(website="acme.com", source="a"),
        DiscoveredCompany(website="https://www.acme.com/contact", source="b", phone="+977 1 4412345"),
        DiscoveredCompany(website="facebook.com/acme", source="a"),
        DiscoveredCompany(website="", source="a"),
        DiscoveredCompany(website="beta.org", source="a"),
    ]
    out = dedupe(items, 10)
    assert [o.domain for o in out] == ["acme.com", "beta.org"]
    assert out[0].phone == "+977 1 4412345", "fields merged from duplicates"
    assert len(dedupe(items, 1)) == 1


def test_osm_query_and_parse(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    seen = {}

    def handler(req: httpx.Request):
        if "nominatim" in req.url.host:
            seen["nominatim"] = dict(req.url.params)
            return httpx.Response(200, json=[{"osm_type": "node", "osm_id": 1}, {"osm_type": "relation", "osm_id": 4583244}])
        from urllib.parse import unquote_plus

        body = unquote_plus(req.content.decode())
        seen["overpass"] = body
        return httpx.Response(200, json={"elements": [
            {"type": "node", "id": 1, "tags": {"name": "Acme Soft", "website": "https://acme-soft.com.np;http://x.com",
                                               "phone": "+977-1-4412345", "addr:city": "Kathmandu"}},
            {"type": "way", "id": 2, "tags": {"name": "No site"}},
            {"type": "node", "id": 3, "tags": {"name": "B", "contact:website": "b-tech.com.np", "email": "info@b-tech.com.np"}},
        ]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        out = OSMSource().discover(T, c)
    assert seen["nominatim"]["city"] == "Kathmandu" and seen["nominatim"]["countrycodes"] == "np"
    assert "area(id:3604583244)" in seen["overpass"]
    assert "software" in seen["overpass"] and '"office"~' in seen["overpass"]
    assert [o.website for o in out] == ["https://acme-soft.com.np", "b-tech.com.np"]
    assert out[0].phone == "+977-1-4412345" and out[1].email == "info@b-tech.com.np"


def test_osm_keyword_escaping():
    q = OSMSource().build_query(None, Target("t", ['a"b', "c|d"], "NP", None, None, 5, []), 5)
    assert 'a\\"b' in q and "c\\|d" in q
    assert 'area["ISO3166-1"="NP"]' in q


def test_google_places(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "google_places_api_key", "k")
    calls = []

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        calls.append(body)
        assert req.headers["X-Goog-Api-Key"] == "k"
        if "pageToken" not in body:
            return httpx.Response(200, json={"places": [
                {"id": "p1", "displayName": {"text": "Acme"}, "websiteUri": "https://acme.com", "businessStatus": "OPERATIONAL",
                 "addressComponents": [{"types": ["locality"], "longText": "Kathmandu"}, {"types": ["country"], "shortText": "NP"}]},
                {"id": "p2", "displayName": {"text": "NoWeb"}},
            ], "nextPageToken": "t2"})
        return httpx.Response(200, json={"places": [{"id": "p3", "websiteUri": "https://beta.com"}]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        out = GooglePlacesSource().discover(T, c)
    assert calls[0]["textQuery"] == "software in Kathmandu, NP" and calls[0]["regionCode"] == "NP"
    assert [o.website for o in out] == ["https://acme.com", "https://beta.com"]
    assert out[0].business_status == "OPERATIONAL" and out[0].city == "Kathmandu"


def test_run_discovery_collects_errors(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)

    def handler(req):
        return httpx.Response(429)

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        items, errors = run_discovery(["osm", "google_places", "nope"],
                                      Target("t", [], "NP", None, None, 5, []), c)
    assert items == []
    assert any("osm" in e for e in errors) and any("not configured" in e for e in errors) and any("unknown" in e for e in errors)


# ----------------------------------------------------------------------------- scheduler tasks
def test_scheduler_dispatch(client, admin, db):
    from app.models import Campaign, CampaignRun
    from app.worker import tasks

    r = client.post("/api/campaigns", headers=admin, json={"name": "s", "sources": ["manual"], "seed_urls": ["acme-soft.com.np"],
                                                           "schedule_cron": "*/5 * * * *"})
    cid = r.json()["id"]
    assert tasks.dispatch_scheduled_task() == 0, "not due yet"
    c = db.get(Campaign, cid)
    c.next_run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert tasks.dispatch_scheduled_task() == 1
    db.expire_all()
    runs = db.query(CampaignRun).filter_by(campaign_id=cid).all()
    assert len(runs) == 1 and runs[0].trigger == "schedule" and runs[0].status == "completed"
    nxt = db.get(Campaign, cid).next_run_at
    assert nxt.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc)
    # inactive campaigns are skipped
    c = db.get(Campaign, cid)
    c.is_active, c.next_run_at = False, datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert tasks.dispatch_scheduled_task() == 0


def test_reaper_and_refresh_and_digest(client, admin, db):
    from app.models import CampaignRun, Company
    from app.worker import tasks

    r = client.post("/api/campaigns", headers=admin, json={"name": "s", "sources": ["manual"], "seed_urls": ["a.com"]})
    old = datetime.now(timezone.utc) - timedelta(hours=10)
    db.add(CampaignRun(campaign_id=r.json()["id"], status="processing", started_at=old))
    db.add(Company(domain="acme-soft.com.np", website_url="https://acme-soft.com.np/",
                   last_crawled_at=datetime.now(timezone.utc) - timedelta(days=400)))
    db.commit()
    assert tasks.reap_stuck_runs_task() == 1
    assert tasks.refresh_stale_task() == 1
    db.expire_all()
    comp = db.query(Company).filter_by(domain="acme-soft.com.np").one()
    assert comp.site_status == "live" and comp.last_crawled_at.replace(tzinfo=timezone.utc) > old
    digest = tasks.daily_digest_task()
    assert digest["new_leads"] >= 1


def test_internal_error_is_contained(client, admin, db, monkeypatch):
    """A bug while processing one company must not kill the run."""
    from app.models import CampaignRun
    from app.services import pipeline

    real = pipeline.apply_crawl

    def flaky(db_, comp, cr, **kw):
        if comp.domain == "acme-parked.com":
            raise RuntimeError("boom")
        return real(db_, comp, cr, **kw)

    monkeypatch.setattr(pipeline, "apply_crawl", flaky)
    r = client.post("/api/campaigns", headers=admin, json={"name": "s", "sources": ["manual"],
                                                           "seed_urls": ["acme-soft.com.np", "acme-parked.com"]})
    client.post(f"/api/campaigns/{r.json()['id']}/run", headers=admin)
    run = db.query(CampaignRun).one()
    assert run.status == "completed" and run.processed == 1 and run.failed == 1


def test_orphaned_crawl_jobs_are_closed(client, admin, db):
    from app.models import CampaignRun, Company, CrawlJob
    from app.services.pipeline import process_company
    from app.worker import tasks

    r = client.post("/api/campaigns", headers=admin, json={"name": "s", "sources": ["manual"], "seed_urls": ["a.com"]})
    run = CampaignRun(campaign_id=r.json()["id"], status="processing", total=1)
    comp = Company(domain="acme-soft.com.np", website_url="https://acme-soft.com.np/")
    db.add_all([run, comp])
    db.commit()
    old = datetime.now(timezone.utc) - timedelta(hours=2)
    db.add(CrawlJob(company_id=comp.id, run_id=run.id, status="running", started_at=old))   # killed mid-task
    db.add(CrawlJob(company_id=comp.id, run_id=None, status="running", started_at=old))     # refresh job, killed
    db.commit()
    process_company(db, comp.id, run.id)  # redelivered task
    tasks.reap_stuck_runs_task()
    db.expire_all()
    statuses = sorted(j.status for j in db.query(CrawlJob).all())
    assert statuses == ["done", "failed", "failed"]
    assert db.get(CampaignRun, run.id).status == "completed"
