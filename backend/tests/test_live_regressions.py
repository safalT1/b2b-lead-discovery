"""Regressions for bugs found when crawling the real internet (2 Oct 2026 live test)."""
import httpx

from app.services.crawler import crawl_site
from app.services.discovery.base import Target
from app.services.discovery.sources import OSMSource
from app.services.enrich import classify_industry, detect_tech
from app.services.extract import parse_page
from app.services.people import find_people

HTML = {"content-type": "text/html"}


def _client(routes, dns_fail=()):
    def handler(req: httpx.Request):
        if req.url.host in dns_fail:
            raise httpx.ConnectError("[Errno -2] Name or service not known", request=req)
        body = routes.get((req.url.host, req.url.path))
        if body is None:
            return httpx.Response(404, text="nf", headers=HTML)
        return httpx.Response(200, text=body, headers=HTML if req.url.path != "/robots.txt" else {"content-type": "text/plain"})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_f1soft_style_robots_longest_match_wins():
    robots = "User-agent: *\nDisallow: /\n\nAllow: /$\nAllow: /about\nAllow: /contact\n"
    home = '<a href="/contact">Contact</a><a href="/careers">Careers</a><a href="/about">About</a>'
    calls = []
    routes = {("f1.com", "/robots.txt"): robots, ("f1.com", "/"): home,
              ("f1.com", "/contact"): "<a href='mailto:info@f1.com'>m</a>", ("f1.com", "/about"): "about",
              ("f1.com", "/careers"): "careers"}
    c = _client(routes)
    c.event_hooks["request"] = [lambda r: calls.append(r.url.path)]
    cr = crawl_site("f1.com", client=c)
    assert cr.site_status == "live"
    assert "/contact" in calls and "/careers" not in calls


def test_bare_domain_without_dns_falls_back_to_www():
    routes = {("www.techco.com.np", "/"): "<title>TechCo</title><a href='mailto:info@techco.com.np'>m</a>"}
    cr = crawl_site("techco.com.np", client=_client(routes, dns_fail={"techco.com.np"}))
    assert cr.site_status == "live" and cr.final_url.startswith("https://www.techco.com.np")
    assert cr.domain == "techco.com.np"


def test_no_phantom_shopify_wix_from_missing_headers():
    assert detect_tech("<html><body>Example Domain</body></html>", {"server": "cloudflare"}) == ["Cloudflare"]
    assert "Wix" in detect_tech("", {"x-wix-request-id": "abc"})


def test_under_construction_is_placeholder_not_construction_industry():
    page = "<title>Site Under Construction</title><h1>Site under construction</h1>"
    routes = {("yomari-like.com", "/"): page}
    cr = crawl_site("yomari-like.com", client=_client(routes))
    assert cr.site_status == "parked"
    assert classify_industry("Site Under Construction") is None


def test_ai_company_classified_as_it():
    head = "Fusemachines | Unleash your AI Transformation with AI Products and AI Solutions"
    body = "Our online store partners... artificial intelligence and machine learning, data science teams"
    assert classify_industry(body, "IT & Software", headline=head) == "IT & Software"
    assert classify_industry("data labeling and data annotation for computer vision", headline="CloudFactory AI solutions") == "IT & Software"


def test_heading_not_a_person():
    text = "Our Global Footprint\nVP\nAndrea Cubitt\nCEO"
    names = {p.name for p in find_people(text, "u")}
    assert names == {"Andrea Cubitt"}


def test_email_with_fake_tld_and_role_labels():
    pd = parse_page("<p>shared internally@acme.through the team. pr@acme.com, noreply@acme.com,"
                    " ram.thapa@acme.com</p><a href='https://www.linkedin.com/in/ram-thapa'>x</a>"
                    "<a href='https://www.linkedin.com/company/acme'>y</a>", "https://acme.com/", None)
    emails = {c.value: c.label for c in pd.contacts if c.type == "email"}
    assert emails == {"pr@acme.com": "generic", "ram.thapa@acme.com": "personal"}
    socials = {c.label for c in pd.contacts if c.type == "social"}
    assert socials == {"linkedin", "linkedin_profile"}


def test_overpass_falls_back_to_mirror(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    from app.config import get_settings

    first, second = (httpx.URL(u).host for u in get_settings().overpass_urls[:2])
    hosts = []

    def handler(req):
        hosts.append(req.url.host)
        if req.url.host == first:
            return httpx.Response(502, text="This Overpass API server is currently at capacity")
        return httpx.Response(200, json={"elements": [{"type": "node", "id": 1, "tags": {"name": "A", "website": "a.com"}}]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        out = OSMSource().discover(Target("t", [], "NP", None, None, 5, []), c)
    assert [o.website for o in out] == ["a.com"]
    assert hosts == [first, second]
