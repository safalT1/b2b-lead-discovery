import httpx
import pytest

from app.config import get_settings
from app.services.crawler import crawl_site
from app.services.enrich import classify_industry, detect_tech, find_opportunities
from app.services.fetcher import SiteFetcher
from app.services.scoring import ScoreInput, score_lead
from app.services.verify import verify_email


def test_full_site_crawl(fake_web):
    cr = crawl_site("acme-soft.com.np", region="NP")
    assert cr.site_status == "live"
    assert cr.has_ssl is True
    urls = {p.url for p in cr.pages}
    assert "https://acme-soft.com.np/contact" in urls
    assert "https://acme-soft.com.np/our-team" in urls
    assert len(cr.pages) <= get_settings().max_pages_per_site
    assert not any(u.endswith(".pdf") for u in fake_web)
    assert not any("other-company.com" in u for u in fake_web), "must not crawl other sites"


@pytest.mark.parametrize("site,status", [
    ("acme-parked.com", "parked"),
    ("blocked-site.com", "blocked"),
    ("broken-site.com", "error"),
    ("down-site.com", "down"),
    ("slow-site.com", "down"),
    ("pdf-site.com", "error"),
])
def test_site_statuses(fake_web, site, status):
    cr = crawl_site(site)
    assert cr.site_status == status, cr.error
    if status == "blocked":
        assert not any(u.endswith("blocked-site.com/") for u in fake_web), "robots.txt must be respected"


def test_redirect_to_new_domain(fake_web):
    cr = crawl_site("oldbrand.de", region="DE")
    assert cr.site_status == "redirect"
    assert cr.final_domain == "newbrand.de"
    emails = {c.value for p in cr.pages for c in p.contacts if c.type == "email"}
    assert "info@newbrand.de" in emails


def test_http_only_site_has_no_ssl(fake_web):
    cr = crawl_site("httponly-site.com")
    assert cr.site_status == "live" and cr.has_ssl is False


def test_ssrf_guard_blocks_private_addresses():
    s = get_settings().model_copy(update={"allow_private_networks": False, "respect_robots_txt": False})
    with SiteFetcher(s) as f:
        for url in ("http://127.0.0.1/", "http://169.254.169.254/latest/meta-data/", "http://10.0.0.5/"):
            page = f.fetch(url)
            assert page.error and page.error.startswith("ssrf_blocked"), url


def test_redirect_into_private_network_is_blocked():
    def handler(req: httpx.Request):
        return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})

    s = get_settings().model_copy(update={"allow_private_networks": False, "respect_robots_txt": False})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    with SiteFetcher(s, client=client) as f:
        page = f.fetch("http://93.184.216.34/")  # public IP literal: passes first check
    assert page.error and page.error.startswith("ssrf_blocked")


def test_page_size_cap():
    big = "<html>" + "x" * 5_000_000 + "</html>"

    def handler(req):
        return httpx.Response(200, text=big, headers={"content-type": "text/html"})

    s = get_settings().model_copy(update={"respect_robots_txt": False, "max_page_bytes": 100_000})
    with SiteFetcher(s, client=httpx.Client(transport=httpx.MockTransport(handler))) as f:
        p = f.fetch("https://big.com/")
    assert p.ok and len(p.html) < 200_000


def test_industry_tech_and_opportunities():
    from tests.fakeweb import ACME_HOME

    assert classify_industry("We offer software and web development and cloud devops") == "IT & Software"
    assert classify_industry("hello world") is None
    tech = detect_tech(ACME_HOME, {"server": "nginx", "x-powered-by": "PHP/7.4"})
    assert {"WordPress", "jQuery", "Google Tag Manager", "Nginx", "PHP"} <= set(tech)
    ops = find_opportunities(html=ACME_HOME, has_ssl=False, response_time_ms=6000, tech=tech,
                             has_contact_form=False, has_email=False, slow_ms=4000)
    joined = " | ".join(ops)
    for frag in ("No HTTPS", "Slow website", "viewport", "Outdated jQuery 1.12", "Stale website (copyright 2019)",
                 "No visible contact"):
        assert frag in joined, frag
    assert not any("analytics" in o.lower() for o in ops)  # GTM present


def test_scoring_bounds_and_down_cap():
    full = ScoreInput("live", True, True, True, True, True, True, 3, True, True, 5, True)
    s, b = score_lead(full)
    assert s == 100 and sum(b.values()) == 100
    down = ScoreInput("down", True, True, True, True, True, True, 3, True, True, 5, True)
    assert score_lead(down)[0] <= 20
    empty = ScoreInput("live", False, False, False, False, False, False, 0, False, False, 0, False)
    assert score_lead(empty)[0] == 7


def test_verify_email_without_dns():
    assert verify_email("bad@@x", check_dns=False)[0] is False
    assert verify_email("a@mailinator.com", check_dns=False) == (False, "disposable domain")
    assert verify_email("someone@gmail.com", check_dns=False) == (None, "free mailbox provider")


def test_verify_email_mx(monkeypatch):
    from app.services import verify

    monkeypatch.setattr(verify, "has_mx", lambda d: d == "good.com")
    assert verify.verify_email("a@good.com", check_dns=True)[0] is True
    assert verify.verify_email("a@nomx.com", check_dns=True)[0] is False


@pytest.mark.parametrize("robots_status,expected", [(403, "live"), (404, "live"), (503, "blocked")])
def test_robots_rfc9309_semantics(robots_status, expected):
    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(robots_status, text="")
        return httpx.Response(200, text="<html><body>hi</body></html>", headers={"content-type": "text/html"})

    cr = crawl_site("rfc-site.com", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert cr.site_status == expected


def test_agency_credit_email_marked_third_party():
    from app.services.extract import parse_page

    pd = parse_page("<footer><p>Website designed by Pixel Co - hi@pixelco.com</p><p>info@shop.com</p></footer>",
                    "https://shop.com/", None)
    emails = {c.value: c for c in pd.contacts if c.type == "email"}
    assert emails["hi@pixelco.com"].label == "third_party"
    assert emails["info@shop.com"].label == "generic"
