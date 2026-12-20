"""URL / domain normalisation and network-safety helpers."""
from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urljoin, urlsplit, urlunsplit

import tldextract

# Use the bundled public-suffix snapshot: no network call at import time.
_extract = tldextract.TLDExtract(suffix_list_urls=())

# Domains that are never a company's own website.
NON_COMPANY_DOMAINS = {
    "facebook.com", "instagram.com", "linkedin.com", "twitter.com", "x.com", "youtube.com",
    "tiktok.com", "google.com", "goo.gl", "bit.ly", "wa.me", "whatsapp.com", "t.me",
    "wikipedia.org", "yelp.com", "tripadvisor.com", "booking.com", "pinterest.com",
    "blogspot.com", "wordpress.com", "wixsite.com", "linktr.ee", "maps.app.goo.gl",
}


class InvalidURL(ValueError):
    pass


def normalize_url(raw: str) -> str:
    """Return a canonical http(s) URL for a user/discovery supplied website string."""
    if not raw or not raw.strip():
        raise InvalidURL("empty url")
    raw = raw.strip().strip("<>\"'")
    if re.match(r"^[a-zA-Z][\w+.-]*:(?!//|\d)", raw):  # mailto:, tel:, javascript: ...
        raise InvalidURL(f"not a website: {raw[:40]!r}")
    if "://" not in raw:
        raw = "http://" + raw
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https"):
        raise InvalidURL(f"unsupported scheme: {parts.scheme}")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or " " in host:
        raise InvalidURL(f"no host in {raw!r}")
    if parts.username or parts.password:
        raise InvalidURL("credentials in URL are not allowed")
    netloc = host
    if parts.port and parts.port not in (80, 443):
        netloc = f"{host}:{parts.port}"
    path = parts.path or "/"
    return urlunsplit((parts.scheme, netloc, path, "", ""))


def domain_of(url: str) -> str:
    """Registrable domain used as the de-duplication key, e.g. 'shop.acme.co.uk' -> 'acme.co.uk'.

    IP addresses and single-label hosts (e.g. localhost) are kept as-is, including the port.
    """
    parts = urlsplit(url if "://" in url else "http://" + url)
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise InvalidURL(f"no host in {url!r}")
    port = f":{parts.port}" if parts.port and parts.port not in (80, 443) else ""
    try:
        ipaddress.ip_address(host)
        return host + port
    except ValueError:
        pass
    ext = _extract(host)
    if not ext.suffix:
        return host + port
    reg = f"{ext.domain}.{ext.suffix}"
    return reg + port


def is_company_domain(domain: str) -> bool:
    d = domain.split(":")[0]
    return not any(d == bad or d.endswith("." + bad) for bad in NON_COMPANY_DOMAINS)


def same_site(url: str, domain: str) -> bool:
    try:
        return domain_of(url) == domain
    except InvalidURL:
        return False


def absolutize(base: str, href: str) -> str | None:
    if not href:
        return None
    href = href.strip()
    if href.startswith(("javascript:", "#", "data:")):
        return None
    try:
        u = urljoin(base, href)
    except ValueError:
        return None
    return u.split("#", 1)[0]


def is_public_host(host: str) -> bool:
    """Resolve host and ensure every address is publicly routable (SSRF protection)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return True  # unresolvable: let the fetch fail naturally as 'down'
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    return True
