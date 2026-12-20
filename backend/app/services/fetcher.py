"""Polite HTTP fetcher: robots.txt, per-site rate limit, size cap, SSRF-safe redirects."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

import httpx
from protego import Protego

from app.config import Settings, get_settings
from app.services.normalize import is_public_host

log = logging.getLogger(__name__)

HTML_TYPES = ("text/html", "application/xhtml+xml")

# Test seam: when set, all crawler HTTP traffic goes through this transport (e.g. httpx.MockTransport).
TRANSPORT_OVERRIDE: httpx.BaseTransport | None = None
MAX_REDIRECTS = 5


@dataclass
class Page:
    url: str
    final_url: str
    status: int | None = None
    headers: dict[str, str] = field(default_factory=dict)
    html: str = ""
    elapsed: float = 0.0
    error: str | None = None
    redirects: list[str] = field(default_factory=list)
    rendered: bool = False

    @property
    def ok(self) -> bool:
        return self.error is None and self.status is not None and 200 <= self.status < 300


class BlockedByRobots(Exception):
    pass


class SiteFetcher:
    """One instance per website being crawled (keeps robots rules + rate limit state)."""

    def __init__(self, settings: Settings | None = None, client: httpx.Client | None = None):
        self.s = settings or get_settings()
        self._own_client = client is None
        self.client = client or httpx.Client(
            timeout=httpx.Timeout(self.s.request_timeout),
            headers={
                "User-Agent": self.s.user_agent,
                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
                "Accept-Language": "en;q=0.9,*;q=0.5",
            },
            follow_redirects=False,
            verify=True,
            transport=TRANSPORT_OVERRIDE,
        )
        # origin -> parsed rules; None = no restrictions; "DENY" = treat as fully disallowed
        self._robots: dict[str, Protego | str | None] = {}
        self._last_request: float = 0.0
        self.pages_fetched = 0

    # -- lifecycle -------------------------------------------------------------
    def close(self) -> None:
        if self._own_client:
            self.client.close()

    def __enter__(self) -> SiteFetcher:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- helpers ---------------------------------------------------------------
    def _throttle(self) -> None:
        wait = self.s.per_domain_delay - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

    def _check_host(self, url: str) -> None:
        if self.s.allow_private_networks:
            return
        host = urlsplit(url).hostname or ""
        if not is_public_host(host):
            raise PermissionError(f"refusing to fetch non-public address: {host}")

    def _robots_for(self, url: str) -> Protego | str | None:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin in self._robots:
            return self._robots[origin]
        rp: Protego | str | None = None
        try:
            target = origin + "/robots.txt"
            for _ in range(4):  # follow redirects manually so every hop is SSRF-checked
                self._check_host(target)
                r = self.client.get(target)
                if r.is_redirect and r.next_request is not None:
                    target = str(r.next_request.url)
                    continue
                break
            # RFC 9309: 4xx = no rules (crawl allowed); 5xx = unreachable (assume full disallow).
            # Rules: longest match wins, Allow beats Disallow on ties, '*' and '$' supported (protego).
            if r.status_code >= 500:
                rp = "DENY"
            elif r.status_code >= 400:
                rp = None
            else:
                rp = Protego.parse(r.text[:500_000])
        except Exception:  # network error: let the homepage fetch decide (site is probably down)
            rp = None
        self._robots[origin] = rp
        return rp

    def allowed(self, url: str) -> bool:
        if not self.s.respect_robots_txt:
            return True
        rp = self._robots_for(url)
        if rp is None:
            return True
        if rp == "DENY":
            return False
        assert isinstance(rp, Protego)
        return rp.can_fetch(url, "LeadBot") and rp.can_fetch(url, self.s.user_agent)

    def crawl_delay(self, url: str) -> float | None:
        rp = self._robots_for(url) if self.s.respect_robots_txt else None
        if not isinstance(rp, Protego):
            return None
        d = rp.crawl_delay("LeadBot")
        return float(d) if d else None

    # -- main entry ------------------------------------------------------------
    def fetch(self, url: str, *, check_robots: bool = True) -> Page:
        page = Page(url=url, final_url=url)
        if check_robots and not self.allowed(url):
            page.error = "blocked_by_robots"
            return page
        delay = self.crawl_delay(url)
        if delay and delay > self.s.per_domain_delay:
            self.s = self.s.model_copy(update={"per_domain_delay": min(delay, 30.0)})

        current = url
        start = time.monotonic()
        try:
            for _ in range(MAX_REDIRECTS + 1):
                self._check_host(current)
                self._throttle()
                with self.client.stream("GET", current) as resp:
                    if resp.is_redirect and "location" in resp.headers:
                        nxt = str(resp.next_request.url) if resp.next_request else None
                        if not nxt:
                            break
                        page.redirects.append(current)
                        current = nxt
                        continue
                    page.status = resp.status_code
                    page.headers = {k.lower(): v for k, v in resp.headers.items()}
                    page.final_url = str(resp.url)
                    ctype = page.headers.get("content-type", "")
                    if ctype and not any(t in ctype for t in HTML_TYPES):
                        page.error = f"non_html:{ctype.split(';')[0]}"
                        break
                    body = bytearray()
                    for chunk in resp.iter_bytes():
                        body.extend(chunk)
                        if len(body) > self.s.max_page_bytes:
                            break
                    del body[self.s.max_page_bytes :]  # a single chunk may overshoot the cap
                    enc = resp.encoding or "utf-8"
                    try:
                        page.html = bytes(body).decode(enc, errors="replace")
                    except LookupError:
                        page.html = bytes(body).decode("utf-8", errors="replace")
                    break
            else:
                page.error = "too_many_redirects"
        except PermissionError as e:
            page.error = f"ssrf_blocked: {e}"
        except httpx.ConnectError as e:
            page.error = f"connect_error: {_short(e)}"
        except httpx.TimeoutException:
            page.error = "timeout"
        except httpx.HTTPError as e:
            page.error = f"http_error: {_short(e)}"
        page.elapsed = time.monotonic() - start
        if page.status is not None:
            self.pages_fetched += 1
        if page.ok and self.s.use_playwright and _looks_js_only(page.html):
            rendered = render_with_playwright(page.final_url, self.s)
            if rendered:
                page.html, page.rendered = rendered, True
        return page


def _short(e: Exception) -> str:
    return str(e)[:200] or e.__class__.__name__


def _looks_js_only(html: str) -> bool:
    """Heuristic: an SPA shell with almost no visible text."""
    import re

    text = re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", html, flags=re.S | re.I)
    return len(text.split()) < 40 and "<script" in html.lower()


def render_with_playwright(url: str, settings: Settings) -> str | None:  # pragma: no cover - optional
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        log.info("playwright not installed; skipping JS render for %s", url)
        return None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(user_agent=settings.user_agent)
            pg = ctx.new_page()
            pg.goto(url, timeout=int(settings.request_timeout * 1000), wait_until="networkidle")
            html = pg.content()
            browser.close()
            return html
    except Exception as e:
        log.warning("playwright render failed for %s: %s", url, e)
        return None


def https_variant(url: str) -> str:
    p = urlsplit(url)
    return urlunsplit(("https", p.netloc, p.path, p.query, ""))
