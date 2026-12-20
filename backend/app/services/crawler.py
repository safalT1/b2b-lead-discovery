"""Crawl a single company website: status check + a handful of high-value pages."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.config import Settings, get_settings
from app.models import SiteStatus
from app.services.extract import PageData, candidate_pages, parse_page
from app.services.fetcher import Page, SiteFetcher
from app.services.normalize import domain_of, normalize_url

PARKED_RE = re.compile(
    r"this domain (name )?(is|may be) for sale|buy this domain|domain is parked|this (web )?page is parked|"
    r"parked free|sedoparking|parkingcrew|bodis\.com|afternic|hugedomains|dan\.com/|domain parking|"
    r"register this domain|this domain has expired|is available for purchase|account suspended|"
    r"site (is )?under construction|website (is )?under construction|we.?re (building|launching)|coming soon</|"
    r"index of /|default web site page|welcome to nginx|apache2 (ubuntu|debian) default page|it works!</",
    re.I,
)


@dataclass
class CrawlResult:
    input_url: str
    domain: str
    site_status: str = SiteStatus.unknown.value
    final_url: str | None = None
    final_domain: str | None = None
    http_status: int | None = None
    has_ssl: bool | None = None
    response_time_ms: int | None = None
    headers: dict[str, str] = field(default_factory=dict)
    homepage_html: str = ""
    pages: list[PageData] = field(default_factory=list)
    pages_fetched: int = 0
    error: str | None = None


def _with_scheme(url: str, scheme: str) -> str:
    p = urlsplit(url)
    return urlunsplit((scheme, p.netloc, "/", "", ""))


def is_parked(html: str) -> bool:
    return bool(PARKED_RE.search(html[:50_000]))


def crawl_site(
    website_url: str,
    *,
    region: str | None = None,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
) -> CrawlResult:
    s = settings or get_settings()
    url = normalize_url(website_url)
    res = CrawlResult(input_url=url, domain=domain_of(url))

    with SiteFetcher(s, client=client) as f:
        # 1) Homepage: prefer HTTPS, fall back to HTTP.
        home: Page = f.fetch(_with_scheme(url, "https"))
        if home.error and not home.error.startswith(("blocked_by_robots", "ssrf")) and home.status is None:
            plain = f.fetch(_with_scheme(url, "http"))
            if plain.status is not None or plain.error == "blocked_by_robots":
                home = plain
                res.has_ssl = urlsplit(plain.final_url).scheme == "https"
            else:
                res.has_ssl = False
        else:
            res.has_ssl = urlsplit(home.final_url).scheme == "https" if home.status is not None else None

        # Many sites (common for .np/.in/.lk domains) only have DNS for the www. host.
        host = urlsplit(url).hostname or ""
        if home.status is None and home.error and "connect_error" in home.error and not host.startswith("www."):
            www = urlsplit(url)._replace(netloc="www." + urlsplit(url).netloc).geturl()
            alt = f.fetch(_with_scheme(www, "https"))
            if alt.status is None and alt.error != "blocked_by_robots":
                alt = f.fetch(_with_scheme(www, "http"))
            if alt.status is not None or alt.error == "blocked_by_robots":
                home = alt
                res.has_ssl = urlsplit(alt.final_url).scheme == "https"

        res.final_url = home.final_url
        res.http_status = home.status
        res.headers = home.headers
        res.response_time_ms = int(home.elapsed * 1000) if home.status is not None else None
        res.pages_fetched = f.pages_fetched

        if home.error == "blocked_by_robots":
            res.site_status, res.error = SiteStatus.blocked.value, "robots.txt disallows crawling"
            return res
        if home.error and home.error.startswith("ssrf"):
            res.site_status, res.error = SiteStatus.error.value, home.error
            return res
        if home.status is None:
            res.site_status, res.error = SiteStatus.down.value, home.error
            return res
        if home.status >= 400:
            res.site_status, res.error = SiteStatus.error.value, f"HTTP {home.status}"
            return res
        if home.error:  # e.g. non-HTML homepage
            res.site_status, res.error = SiteStatus.error.value, home.error
            return res

        res.homepage_html = home.html
        if is_parked(home.html):
            res.site_status = SiteStatus.parked.value
            return res

        crawl_domain = res.domain
        try:
            res.final_domain = domain_of(home.final_url)
        except ValueError:
            res.final_domain = res.domain
        if res.final_domain != res.domain:
            res.site_status = SiteStatus.redirect.value
            crawl_domain = res.final_domain
        else:
            res.site_status = SiteStatus.live.value

        # 2) Parse homepage and pick the most valuable internal pages.
        home_data = parse_page(home.html, home.final_url, region)
        res.pages.append(home_data)
        targets = candidate_pages(home_data.links, crawl_domain, max(0, s.max_pages_per_site - 1))
        seen = {home.final_url.rstrip("/")}
        for t in targets:
            if t.rstrip("/") in seen:
                continue
            seen.add(t.rstrip("/"))
            p = f.fetch(t)
            if p.ok and p.html:
                res.pages.append(parse_page(p.html, p.final_url, region))
        res.pages_fetched = f.pages_fetched
    return res
