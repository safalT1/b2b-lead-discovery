"""A tiny fake internet of company websites served through httpx.MockTransport."""
from __future__ import annotations

import json

import httpx


def cf(email: str, key: int = 0x42) -> str:
    """Encode like Cloudflare email protection."""
    return f"{key:02x}" + "".join(f"{ord(c) ^ key:02x}" for c in email)


ACME_JSONLD = json.dumps({
    "@context": "https://schema.org",
    "@graph": [{
        "@type": "Organization",
        "name": "Acme Soft Pvt. Ltd.",
        "telephone": "+977-1-4412345",
        "email": "info@acme-soft.com.np",
        "address": {"@type": "PostalAddress", "streetAddress": "Durbar Marg", "addressLocality": "Kathmandu",
                    "postalCode": "44600", "addressCountry": "NP"},
        "sameAs": ["https://www.linkedin.com/company/acme-soft", "https://twitter.com/acmesoft"],
    }],
})

ACME_HOME = f"""<!doctype html><html lang="en"><head>
<title>Home | Acme Soft</title>
<meta name="description" content="Acme Soft builds custom software, ERP and mobile apps for businesses in Nepal and abroad.">
<script type="application/ld+json">{ACME_JSONLD}</script>
<script src="/js/jquery-1.12.4.min.js"></script>
<script src="https://www.googletagmanager.com/gtm.js?id=GTM-X"></script>
<link rel="stylesheet" href="/wp-content/themes/acme/style.css">
</head><body>
<nav><a href="/">Home</a><a href="/about-us/">About Us</a><a href="/contact">Contact</a>
<a href="/our-team">Our Team</a><a href="/blog/2020/01/post">Blog</a><a href="/brochure.pdf">Brochure</a>
<a href="https://other-company.com/contact">Partner</a><a href="javascript:void(0)">x</a></nav>
<h1>Software development company</h1>
<p>We are a software company offering web development, mobile app development and ERP solutions.</p>
<footer>
 Email: <a href="/cdn-cgi/l/email-protection" class="__cf_email__" data-cfemail="{cf('hello@acme-soft.com.np')}">[email&#160;protected]</a>
 Call <a href="tel:+9779841234567">+977 984-1234567</a>
 <a href="https://www.facebook.com/acmesoft/">Facebook</a>
 <a href="https://www.facebook.com/sharer/sharer.php?u=x">Share</a>
 <a href="https://www.instagram.com/acmesoft">Instagram</a>
 Site by WebAgency - designer@webagency-example.net
 <img src="logo@2x.png"> &copy; 2019 Acme Soft
</footer></body></html>"""

ACME_CONTACT = """<html><head><title>Contact - Acme Soft</title></head><body>
<h1>Contact us</h1>
<p>Sales: <a href="mailto:sales@acme-soft.com.np?subject=Hi">sales@acme-soft.com.np</a></p>
<p>Careers: hr [at] acme-soft [dot] com [dot] np</p>
<p>Office phone: 01-4498765</p>
<address>Durbar Marg, Kathmandu 44600, Nepal</address>
<form action="/send"><input type="email" name="email"><textarea name="msg"></textarea></form>
<p>Do not use: test@example.com, noreply@sentry.io, 5f2b1e3c9a8d7f6e5d4c3b2a1f0e9d8c@sentry.wixpress.com</p>
</body></html>"""

ACME_TEAM = """<html><head><title>Our Team</title></head><body>
<h2>Leadership</h2>
<div class="card"><h3>Ram Bahadur Thapa</h3><p>Chief Executive Officer</p></div>
<div class="card"><h3>Sita Sharma</h3><p>CTO</p></div>
<p>Hari Prasad Koirala, Head of Sales</p>
<div class="card"><h3>Our Team</h3><p>Director of Nothing</p></div>
<p>Contact Us</p>
</body></html>"""

ACME_ABOUT = """<html><head><title>About us</title></head><body>
<p>Founded in 2010, Acme Soft is a leading IT company delivering software, cloud and digital transformation services to over 200 clients.</p>
</body></html>"""

PARKED = "<html><body><h1>acme-parked.com</h1><p>This domain is for sale! Buy this domain today.</p></body></html>"
NEWBRAND = """<html lang="de"><head><title>NewBrand GmbH</title><meta name="viewport" content="width=device-width">
<meta property="og:site_name" content="NewBrand GmbH"></head><body><p>Kontakt: <a href="mailto:info@newbrand.de">info@newbrand.de</a>
Tel. <a href="tel:+493012345678">030 12345678</a></p><script src="https://www.google-analytics.com/analytics.js"></script>
<p>&copy; 2026 NewBrand</p></body></html>"""


def make_transport(extra: dict | None = None, calls: list | None = None) -> httpx.MockTransport:
    """Routes: {(host, path): (status, body | dict-headers-with-body)}."""
    html = {"content-type": "text/html; charset=utf-8"}
    routes: dict[tuple[str, str], tuple[int, str, dict]] = {
        ("acme-soft.com.np", "/"): (200, ACME_HOME, html),
        ("acme-soft.com.np", "/contact"): (200, ACME_CONTACT, html),
        ("acme-soft.com.np", "/our-team"): (200, ACME_TEAM, html),
        ("acme-soft.com.np", "/about-us/"): (200, ACME_ABOUT, html),
        ("acme-soft.com.np", "/robots.txt"): (200, "User-agent: *\nDisallow: /private\n", {"content-type": "text/plain"}),
        ("acme-parked.com", "/"): (200, PARKED, html),
        ("oldbrand.de", "/"): (301, "", {"location": "https://www.newbrand.de/"}),
        ("www.newbrand.de", "/"): (200, NEWBRAND, html),
        ("blocked-site.com", "/robots.txt"): (200, "User-agent: *\nDisallow: /\n", {"content-type": "text/plain"}),
        ("blocked-site.com", "/"): (200, "<html>should not be fetched</html>", html),
        ("broken-site.com", "/"): (500, "oops", html),
        ("pdf-site.com", "/"): (200, "%PDF", {"content-type": "application/pdf"}),
        ("httponly-site.com", "/"): (200, "<html><body><a href='mailto:info@httponly-site.com'>mail</a></body></html>", html),
    }
    routes.update(extra or {})

    def handler(request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if calls is not None:
            calls.append(str(request.url))
        if host in ("down-site.com",):
            raise httpx.ConnectError("Name or service not known", request=request)
        if host == "httponly-site.com" and request.url.scheme == "https":
            raise httpx.ConnectError("SSL handshake failed", request=request)
        if host == "slow-site.com":
            raise httpx.ReadTimeout("timed out", request=request)
        if host not in {h for h, _ in routes} | {"httponly-site.com"}:
            raise httpx.ConnectError("[Errno -2] Name or service not known", request=request)  # like real DNS
        key = (host, path)
        if key not in routes and path.endswith("/") and (host, path.rstrip("/")) in routes:
            key = (host, path.rstrip("/"))
        if key not in routes:
            return httpx.Response(404, text="not found", headers=html)
        status, body, headers = routes[key]
        if callable(body):
            return body(request)
        return httpx.Response(status, text=body, headers=headers, request=request)

    return httpx.MockTransport(handler)
