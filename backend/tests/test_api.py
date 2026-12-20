import csv
import io

from openpyxl import load_workbook


def make_campaign(client, headers, **kw):
    body = {"name": "Nepal IT", "country": "NP", "industry": "IT & Software", "sources": ["manual"],
            "seed_urls": ["acme-soft.com.np", "https://www.acme-soft.com.np/about", "acme-parked.com",
                          "oldbrand.de", "down-site.com", "facebook.com/somepage", "not a url"]}
    body.update(kw)
    r = client.post("/api/campaigns", headers=headers, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def run(client, headers, cid):
    r = client.post(f"/api/campaigns/{cid}/run", headers=headers)
    assert r.status_code == 202, r.text
    return r.json()


# ----------------------------------------------------------------------------- auth
def test_auth_required_and_login(client):
    assert client.get("/api/leads").status_code == 401
    assert client.post("/api/auth/token", data={"username": "admin@leadbot-test.com", "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/token", data={"username": "nobody@x.com", "password": "wrong"}).status_code == 401
    assert client.get("/api/leads", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_roles(client, admin, make_user):
    viewer = make_user("viewer")
    sales = make_user("sales")
    assert client.get("/api/leads", headers=viewer).status_code == 200
    assert client.post("/api/campaigns", headers=viewer, json={"name": "x", "sources": ["manual"], "seed_urls": ["a.com"]}).status_code == 403
    assert client.post("/api/users", headers=sales, json={"email": "z@zz.com", "password": "12345678"}).status_code == 403
    c = make_campaign(client, sales)
    assert client.delete(f"/api/campaigns/{c['id']}", headers=sales).status_code == 403
    assert client.delete(f"/api/campaigns/{c['id']}", headers=admin).status_code == 204


def test_admin_cannot_lock_self_out(client, admin):
    me = client.get("/api/auth/me", headers=admin).json()
    r = client.patch(f"/api/users/{me['id']}", headers=admin, json={"is_active": False})
    assert r.status_code == 400


def test_deactivated_user_rejected(client, admin, make_user):
    sales = make_user("sales")
    uid = client.get("/api/auth/me", headers=sales).json()["id"]
    client.patch(f"/api/users/{uid}", headers=admin, json={"is_active": False})
    assert client.get("/api/leads", headers=sales).status_code == 401


# ----------------------------------------------------------------------------- campaigns
def test_campaign_validation(client, admin):
    bad = [
        {"name": "x", "country": "Nepal", "sources": ["osm"]},
        {"name": "x", "sources": ["bogus"]},
        {"name": "x", "sources": ["manual"]},  # manual without seeds
        {"name": "x", "sources": ["osm"]},  # osm without location
        {"name": "x", "sources": ["google_places"], "country": "NP"},  # no API key
        {"name": "x", "sources": ["manual"], "seed_urls": ["a.com"], "schedule_cron": "every day"},
        {"name": "", "sources": ["manual"], "seed_urls": ["a.com"]},
    ]
    for b in bad:
        r = client.post("/api/campaigns", headers=admin, json=b)
        assert r.status_code in (400, 422), (b, r.text)


def test_campaign_end_to_end(client, admin):
    c = make_campaign(client, admin, schedule_cron="0 2 * * 1")
    assert c["next_run_at"]
    r = run(client, admin, c["id"])
    runs = client.get(f"/api/campaigns/{c['id']}/runs", headers=admin).json()
    last = runs[0]
    assert last["status"] == "completed", last
    # acme (x2 urls -> 1 domain), parked, oldbrand, down ; facebook + invalid dropped
    assert last["discovered"] == 4 and last["total"] == 4
    assert last["processed"] + last["failed"] == 4

    leads = client.get("/api/leads", headers=admin).json()
    assert leads["total"] == 4
    by_domain = {l["domain"]: l for l in leads["items"]}
    acme = by_domain["acme-soft.com.np"]
    assert acme["name"] == "Acme Soft Pvt. Ltd."
    assert acme["site_status"] == "live"
    assert acme["primary_email"] in ("info@acme-soft.com.np", "sales@acme-soft.com.np", "hello@acme-soft.com.np")
    assert acme["primary_phone"].startswith("+977")
    assert acme["industry"] == "IT & Software"
    assert leads["items"][0]["domain"] == "acme-soft.com.np", "sorted by score desc"
    assert by_domain["acme-parked.com"]["site_status"] == "parked"
    assert by_domain["down-site.com"]["site_status"] == "down"
    assert by_domain["oldbrand.de"]["site_status"] == "redirect"

    d = client.get(f"/api/leads/{acme['id']}", headers=admin).json()
    emails = {c["value"]: c for c in d["contacts"] if c["type"] == "email"}
    assert emails["designer@webagency-example.net"]["label"] == "third_party"
    assert emails["designer@webagency-example.net"]["confidence"] < 0.6
    assert {p["name"] for p in d["people"]} >= {"Ram Bahadur Thapa", "Sita Sharma"}
    assert d["address"] and "Kathmandu" in d["address"]
    assert "WordPress" in d["tech_stack"]
    assert any("jQuery" in o for o in d["opportunities"])
    assert d["score"] >= 60 and d["score_breakdown"]
    assert d["description"].startswith("Acme Soft builds")

    # campaign shows lead count & latest run; second run immediately re-uses fresh data
    camp = client.get(f"/api/campaigns/{c['id']}", headers=admin).json()
    assert camp["lead_count"] == 4 and camp["latest_run"]["status"] == "completed"
    r2 = run(client, admin, c["id"])
    runs = client.get(f"/api/campaigns/{c['id']}/runs", headers=admin).json()
    assert runs[0]["status"] == "completed" and runs[0]["total"] == 0 and runs[0]["new_companies"] == 0
    assert r2["id"] != r["id"]

    # filters
    assert client.get("/api/leads?site_status=parked", headers=admin).json()["total"] == 1
    assert client.get("/api/leads?has_email=true", headers=admin).json()["total"] == 2
    assert client.get("/api/leads?q=acme", headers=admin).json()["total"] == 2  # acme-soft + acme-parked
    assert client.get(f"/api/leads?campaign_id={c['id']}&min_score=50", headers=admin).json()["total"] == 1
    assert client.get("/api/leads?sort=bogus", headers=admin).status_code == 422

    stats = client.get("/api/leads/stats", headers=admin).json()
    assert stats["total_leads"] == 4 and stats["with_email"] >= 1 and stats["active_runs"] == 0


def test_concurrent_run_rejected(client, admin, db):
    from app.models import CampaignRun

    c = make_campaign(client, admin)
    db.add(CampaignRun(campaign_id=c["id"], status="processing"))
    db.commit()
    assert client.post(f"/api/campaigns/{c['id']}/run", headers=admin).status_code == 409

    # Test reset unlocks the campaign
    reset_resp = client.post(f"/api/campaigns/{c['id']}/reset", headers=admin)
    assert reset_resp.status_code == 200
    assert reset_resp.json()["latest_run"]["status"] == "failed"
    # Now campaign can run again
    r = client.post(f"/api/campaigns/{c['id']}/run", headers=admin)
    assert r.status_code == 202



def test_campaign_update_revalidates(client, admin):
    c = make_campaign(client, admin)
    assert client.patch(f"/api/campaigns/{c['id']}", headers=admin, json={"country": "XYZ"}).status_code == 422
    r = client.patch(f"/api/campaigns/{c['id']}", headers=admin, json={"name": "Renamed", "schedule_cron": "*/30 * * * *"})
    assert r.status_code == 200 and r.json()["name"] == "Renamed" and r.json()["next_run_at"]


# ----------------------------------------------------------------------------- leads
def test_sales_workflow_and_activity(client, admin, make_user):
    sales = make_user("sales")
    lead = client.post("/api/leads", headers=sales, json={"website": "acme-soft.com.np", "country": "np"}).json()
    assert lead["site_status"] == "live", "crawled right after creation"
    assert client.post("/api/leads", headers=sales, json={"website": "https://acme-soft.com.np/x"}).status_code == 409
    assert client.post("/api/leads", headers=sales, json={"website": "facebook.com/acme"}).status_code == 422
    me = client.get("/api/auth/me", headers=sales).json()
    r = client.patch(f"/api/leads/{lead['id']}", headers=sales,
                     json={"sales_status": "contacted", "assigned_to_id": me["id"], "notes": "Called, follow up Friday"})
    assert r.status_code == 200
    d = r.json()
    assert d["sales_status"] == "contacted" and d["assigned_to_id"] == me["id"]
    actions = [a["action"] for a in d["activities"]]
    assert {"status_changed", "assigned", "note_updated", "created"} <= set(actions)
    assert client.patch(f"/api/leads/{lead['id']}", headers=sales, json={"sales_status": "bogus"}).status_code == 422
    assert client.patch(f"/api/leads/{lead['id']}", headers=sales, json={"assigned_to_id": 9999}).status_code == 422
    assert client.get("/api/leads/99999", headers=sales).status_code == 404
    assert client.post(f"/api/leads/{lead['id']}/recrawl", headers=sales).status_code == 202


def test_export_csv_xlsx_and_formula_injection(client, admin, db):
    from app.models import Company

    client.post("/api/leads", headers=admin, json={"website": "acme-soft.com.np"})
    db.add(Company(domain="evil.com", website_url="http://evil.com/", name="=HYPERLINK(\"http://x\")", score=1))
    db.add(Company(domain="dnc.com", website_url="http://dnc.com/", name="DNC", sales_status="do_not_contact"))
    db.commit()
    r = client.get("/api/leads/export?fmt=csv", headers=admin)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    header, body = rows[0], rows[1:]
    assert header[0] == "name" and "emails" in header
    names = [row[0] for row in body]
    assert "Acme Soft Pvt. Ltd." in names
    assert "'=HYPERLINK(\"http://x\")" in names, "formula must be neutralised"
    assert "DNC" not in names, "do-not-contact excluded from export"
    acme = body[names.index("Acme Soft Pvt. Ltd.")]
    assert "designer@webagency-example.net" not in acme[header.index("emails")]

    r = client.get("/api/leads/export?fmt=xlsx", headers=admin)
    wb = load_workbook(io.BytesIO(r.content))
    ws = wb.active
    assert ws.max_row == 3 and ws.cell(1, 1).value == "name"


def test_csv_import(client, admin):
    content = "Company,Website,Country\nAcme,acme-soft.com.np,NP\nDup,www.acme-soft.com.np,NP\nBad,,NP\nFB,facebook.com/x,\nParked,acme-parked.com,US\n"
    r = client.post("/api/leads/import", headers=admin, files={"file": ("leads.csv", content, "text/csv")})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res == {"received": 5, "created": 2, "skipped": 3, "errors": ["row 4: invalid website"]}
    leads = client.get("/api/leads", headers=admin).json()
    assert {l["domain"] for l in leads["items"]} == {"acme-soft.com.np", "acme-parked.com"}
    assert all(l["last_crawled_at"] for l in leads["items"]), "imported leads are crawled"
    bad = client.post("/api/leads/import", headers=admin, files={"file": ("x.csv", "foo,bar\n1,2\n", "text/csv")})
    assert bad.status_code == 400


# ----------------------------------------------------------------------------- compliance
def test_suppression_hides_and_blocks(client, admin):
    lead = client.post("/api/leads", headers=admin, json={"website": "acme-soft.com.np"}).json()
    assert any(c["value"] == "sales@acme-soft.com.np" for c in lead["contacts"])
    r = client.post("/api/suppression", headers=admin, json={"value": "Sales@Acme-Soft.com.np", "reason": "unsubscribed"})
    assert r.status_code == 201 and r.json()["kind"] == "email"
    d = client.get(f"/api/leads/{lead['id']}", headers=admin).json()
    assert not any(c["value"] == "sales@acme-soft.com.np" for c in d["contacts"])
    # re-crawl must not bring it back
    client.post(f"/api/leads/{lead['id']}/recrawl", headers=admin)
    d = client.get(f"/api/leads/{lead['id']}", headers=admin).json()
    assert not any(c["value"] == "sales@acme-soft.com.np" for c in d["contacts"])
    # domain suppression blocks new leads
    assert client.post("/api/suppression", headers=admin, json={"value": "https://www.acme-parked.com/x"}).json()["value"] == "acme-parked.com"
    assert client.post("/api/leads", headers=admin, json={"website": "acme-parked.com"}).status_code == 409
    assert client.post("/api/suppression", headers=admin, json={"value": "acme-parked.com"}).status_code == 409


def test_erasure(client, admin):
    lead = client.post("/api/leads", headers=admin, json={"website": "acme-soft.com.np"}).json()
    assert client.delete(f"/api/leads/{lead['id']}?suppress=true", headers=admin).status_code == 204
    assert client.get(f"/api/leads/{lead['id']}", headers=admin).status_code == 404
    supp = client.get("/api/suppression", headers=admin).json()
    assert supp[0]["value"] == "acme-soft.com.np"


def test_xss_payload_is_stored_as_text_only(client, admin, db):
    """API returns raw text; dashboard escapes. Make sure nothing executes server-side and JSON is intact."""
    from app.models import Company

    db.add(Company(domain="xss.com", website_url="http://xss.com/", name="<img src=x onerror=alert(1)>"))
    db.commit()
    items = client.get("/api/leads?q=xss", headers=admin).json()["items"]
    assert items[0]["name"] == "<img src=x onerror=alert(1)>"


def test_health_meta_and_dashboard(client, admin):
    assert client.get("/api/health").json()["status"] == "ok"
    meta = client.get("/api/meta", headers=admin).json()
    assert meta["sources"]["google_places"] is False
    page = client.get("/")
    assert page.status_code == 200 and "LeadBot" in page.text
    assert client.get("/js/main.js").status_code == 200
    assert client.get("/css/tokens.css").status_code == 200
    assert client.get("/assets/logo.jpg").status_code == 200


def test_offdomain_emails_kept_when_company_has_no_own_domain_email(client, admin, monkeypatch):
    """Brand site acme.io with mail at acme.com must still yield a usable email."""
    from app.services import fetcher
    from tests.fakeweb import make_transport

    html = {"content-type": "text/html"}
    extra = {("acme-brand.io", "/"): (200, "<html><body><a href='mailto:sales@acme-group.com'>Mail</a></body></html>", html)}
    monkeypatch.setattr(fetcher, "TRANSPORT_OVERRIDE", make_transport(extra))
    lead = client.post("/api/leads", headers=admin, json={"website": "acme-brand.io"}).json()
    assert lead["primary_email"] == "sales@acme-group.com"


def test_undeliverable_emails_do_not_count(client, admin, monkeypatch):
    from app.config import get_settings
    from app.services import verify

    monkeypatch.setattr(get_settings(), "verify_email_mx", True)
    monkeypatch.setattr(verify, "has_mx", lambda d: False)  # every domain fails MX
    lead = client.post("/api/leads", headers=admin, json={"website": "acme-soft.com.np"}).json()
    assert lead["primary_email"] is None
    assert "verified_email" not in lead["score_breakdown"] and "email_unverified" not in lead["score_breakdown"]
    assert client.get("/api/leads?has_email=true", headers=admin).json()["total"] == 0
    assert client.get("/api/leads/stats", headers=admin).json()["with_email"] == 0


def test_admin_bootstrap_is_race_safe(db):
    """Two API processes booting together must not crash on the unique admin email."""
    from app.models import User
    from app.security import ensure_admin_user, hash_password

    ensure_admin_user(db)
    # Simulate the other process: it saw "no users" and now inserts the same admin.
    db.add(User(email="admin@leadbot-test.com", password_hash=hash_password("x"), role="admin"))
    from sqlalchemy.exc import IntegrityError

    try:
        db.commit()
        raise AssertionError("expected unique violation")
    except IntegrityError:
        db.rollback()
    ensure_admin_user(db)  # must be a no-op, not an exception
    assert db.query(User).count() == 1


def test_production_refuses_unsafe_config(monkeypatch):
    import asyncio

    import pytest

    from app.config import get_settings
    from app.main import app, lifespan

    s = get_settings()
    for key, pw in (("short", "Strong-Pass-123"), ("x" * 40, "admin12345")):
        monkeypatch.setattr(s, "environment", "production")
        monkeypatch.setattr(s, "secret_key", key)
        monkeypatch.setattr(s, "admin_password", pw)

        async def boot():
            async with lifespan(app):
                pass

        with pytest.raises(RuntimeError, match="Refusing to start"):
            asyncio.run(boot())
