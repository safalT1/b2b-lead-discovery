"""Discovery must survive busy, broken or misconfigured providers (live failures, 22 Dec 2026).

The campaign \"Healthcare clinics in London\" failed with a DNS-looking message even
though DNS was fine. Causes: two of three Overpass mirrors answer HTTP 200 with a
broken-database HTML page, the Wikidata query was too heavy (502/timeout), and
Geoapify rejected the category id \"healthcare.clinic\" (400) for the whole call.
"""
import pytest
import httpx

from app.services.discovery import http as dhttp
from app.services.discovery.base import Target
from app.services.discovery.sources import (
    DiscoveryError,
    GeoapifySource,
    OSMSource,
    WikidataSource,
    run_discovery,
)

OK = {"elements": [{"type": "node", "id": 1, "tags": {"name": "A", "website": "a.com"}}]}
HTML_200 = (
    '<html><body><p>The data included in this document is from www.openstreetmap.org.</p>'
    '<p><strong style="color:#FF0000">Error</strong>: runtime error: open64: 2 No such file or directory'
    " /opt/osm/db//osm3s_osm_base</p></body></html>"
)


def _target(**kw):
    base = dict(name="t", keywords=[], country="GB", city="London", industry="Healthcare",
                max_results=5, seed_urls=[])
    base.update(kw)
    return Target(**base)


def test_overpass_html_error_page_with_http_200_is_not_success(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    calls = []

    def handler(req):
        if "nominatim" in req.url.host:
            return httpx.Response(200, json=[{"osm_type": "relation", "osm_id": 65606}])
        calls.append(req.url.host)
        if len(calls) == 1:
            return httpx.Response(200, text=HTML_200, headers={"content-type": "text/html"})
        return httpx.Response(200, json=OK)

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        out = OSMSource().discover(_target(), c)

    assert [o.website for o in out] == ["a.com"]
    assert len(calls) == 2, "the broken mirror is skipped, then the next mirror answers"


def test_overpass_all_mirrors_down_gives_readable_error(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)

    def handler(req):
        if "nominatim" in req.url.host:
            return httpx.Response(200, json=[{"osm_type": "relation", "osm_id": 65606}])
        return httpx.Response(200, text=HTML_200, headers={"content-type": "text/html"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(DiscoveryError) as exc:
            OSMSource().discover(_target(), c)

    message = str(exc.value)
    assert "no OpenStreetMap server could answer" in message
    assert "ConnectError" not in message and "Errno" not in message
    assert "No such file or directory" in message, "the server's own reason is kept"


def test_discovery_request_retries_transient_errors(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    attempts = []

    def handler(req):
        attempts.append(1)
        if len(attempts) == 1:
            return httpx.Response(502, text="at capacity")
        return httpx.Response(200, json={"ok": True})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        r = dhttp.request(c, "GET", "https://overpass-api.de/api/interpreter", attempts=2)
    assert r.status_code == 200 and len(attempts) == 2


def test_wikidata_query_avoids_expensive_label_service():
    sparql = WikidataSource().build_query(_target(), 100)
    assert "wdt:P279*" not in sparql, "subclass traversal made the query time out"
    assert "wikibase:label" not in sparql, "the label service took 16s per request"
    assert 'wdt:P297 "GB"' in sparql and "rdfs:label" in sparql


def test_wikidata_filters_keywords_in_python():
    def handler(req):
        return httpx.Response(200, json={"results": {"bindings": [
            {"item": {"value": "http://www.wikidata.org/entity/Q1"},
             "itemLabel": {"value": "London Dental Studio"}, "website": {"value": "https://dental.co.uk"},
             "hqLabel": {"value": "London"}},
            {"item": {"value": "http://www.wikidata.org/entity/Q2"},
             "itemLabel": {"value": "A Bookshop"}, "website": {"value": "https://books.co.uk"},
             "hqLabel": {"value": "London"}},
        ]}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        out = WikidataSource().discover(_target(keywords=["dental"]), c)
    assert [o.website for o in out] == ["https://dental.co.uk"]


def test_geoapify_drops_unsupported_category_and_retries(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "geoapify_api_key", "k")
    seen = []

    def handler(req):
        if "geocode" in req.url.path:
            return httpx.Response(200, json={"results": [{"lat": 51.5, "lon": -0.12}]})
        categories = req.url.params.get("categories", "")
        seen.append(categories)
        if "healthcare.bogus" in categories:
            return httpx.Response(400, json={"statusCode": 400, "message":
                                             'Invalid parameters. Category "healthcare.bogus" is not supported.'})
        return httpx.Response(200, json={"features": [{"properties": {
            "name": "Dental Clinic", "website": "https://dental.co.uk", "place_id": "p1",
            "categories": ["healthcare.dentist"], "city": "London", "country_code": "gb",
        }}]})

    import app.services.discovery.sources as sources
    monkeypatch.setitem(sources.GEOAPIFY_INDUSTRY_CATEGORIES, "Healthcare",
                        ["healthcare.bogus", "healthcare.dentist"])

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        out = GeoapifySource().discover(_target(keywords=[]), c)

    assert seen[0] == "healthcare.bogus,healthcare.dentist"
    assert seen[1] == "healthcare.dentist", "the rejected category is dropped, the call is retried"
    assert [o.website for o in out] == ["https://dental.co.uk"]


def test_one_broken_provider_does_not_stop_the_run(monkeypatch):
    import app.services.discovery.sources as sources

    class Boom:
        name = "osm"

        def is_configured(self):
            return True

        def discover(self, target, client):
            raise RuntimeError("unexpected provider crash")

    monkeypatch.setitem(sources.SOURCES, "osm", Boom())

    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))) as c:
        items, errors = run_discovery(["osm", "manual"], _target(seed_urls=["https://ok.com"]), c)

    assert [i.website for i in items] == ["https://ok.com/"]
    assert errors and errors[0].startswith("osm: unexpected provider crash")


def test_discovery_timeouts_are_bounded():
    from app.config import get_settings

    s = get_settings()
    assert s.discovery_connect_timeout < s.discovery_timeout
    assert s.discovery_timeout <= 60
