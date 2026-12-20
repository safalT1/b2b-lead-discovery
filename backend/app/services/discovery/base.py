"""Discovery: find companies (name + website) to crawl, from pluggable sources."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.services.normalize import InvalidURL, domain_of, is_company_domain, normalize_url

log = logging.getLogger(__name__)


@dataclass
class Target:
    """What a discovery source hands to the pipeline."""

    name: str | None
    keywords: list[str]
    country: str | None
    city: str | None
    industry: str | None
    max_results: int
    seed_urls: list[str]


@dataclass
class DiscoveredCompany:
    website: str
    source: str
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    city: str | None = None
    country: str | None = None
    business_status: str | None = None
    source_ref: str | None = None

    @property
    def domain(self) -> str:
        return domain_of(self.website)


class DiscoverySource(Protocol):
    name: str

    def is_configured(self) -> bool: ...

    def discover(self, target: Target, client: httpx.Client) -> list[DiscoveredCompany]: ...


def dedupe(items: list[DiscoveredCompany], limit: int) -> list[DiscoveredCompany]:
    """Normalise websites, drop social/marketplace links, merge by registrable domain."""
    out: dict[str, DiscoveredCompany] = {}
    for it in items:
        try:
            it.website = normalize_url(it.website)
            d = it.domain
        except (InvalidURL, ValueError):
            continue
        if not is_company_domain(d):
            continue
        if d in out:
            prev = out[d]
            for fld in ("name", "phone", "email", "address", "city", "country", "business_status"):
                if not getattr(prev, fld) and getattr(it, fld):
                    setattr(prev, fld, getattr(it, fld))
            continue
        out[d] = it
        if len(out) >= limit:
            break
    return list(out.values())
