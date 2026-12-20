"""Rule-based extraction of contact data from HTML (no AI required)."""
from __future__ import annotations

import html as htmllib
import json
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

import phonenumbers
from selectolax.parser import HTMLParser, Node

from app.services.normalize import absolutize, same_site

log = logging.getLogger(__name__)

# ----------------------------------------------------------------------------- models


@dataclass
class Found:
    type: str  # email | phone | social | form
    value: str
    confidence: float
    source_url: str
    label: str | None = None


@dataclass
class PageData:
    url: str
    title: str = ""
    site_name: str = ""
    description: str = ""
    lang: str = ""
    text: str = ""
    contacts: list[Found] = field(default_factory=list)
    jsonld_orgs: list[dict] = field(default_factory=list)
    address_html: list[str] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)  # (absolute url, anchor text)


# ----------------------------------------------------------------------------- emails

EMAIL_RE = re.compile(r"(?<![\w.+-])([a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]{1,253}\.[a-zA-Z]{2,24})(?![\w-])")
OBFUSCATED_RE = re.compile(
    r"([a-zA-Z0-9._%+-]{1,64})\s*(?:\[\s*at\s*\]|\(\s*at\s*\)|\{\s*at\s*\}|\s+at\s+)\s*"
    r"([a-zA-Z0-9-]{1,63}(?:\s*(?:\[\s*dot\s*\]|\(\s*dot\s*\)|\{\s*dot\s*\}|\s+dot\s+|\.)\s*[a-zA-Z0-9-]{1,63})+)",
    re.I,
)
DOT_RE = re.compile(r"\s*(?:\[\s*dot\s*\]|\(\s*dot\s*\)|\{\s*dot\s*\}|\s+dot\s+)\s*", re.I)

JUNK_EMAIL_DOMAINS = {
    "example.com", "example.org", "domain.com", "email.com", "yourdomain.com", "yoursite.com",
    "sentry.io", "sentry-next.wixpress.com", "wixpress.com", "sentry.wixpress.com", "test.com",
    "mysite.com", "company.com", "website.com", "address.com", "godaddy.com",
}
FILE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".js", ".css", ".ico", ".bmp", ".avif")
GENERIC_LOCALS = {
    "info", "sales", "contact", "hello", "hi", "support", "admin", "office", "enquiries",
    "enquiry", "inquiries", "inquiry", "mail", "team", "help", "service", "marketing",
    "business", "careers", "jobs", "hr", "billing", "accounts", "booking", "reservations",
    "pr", "press", "media", "news", "talent", "talentdevelopment", "recruitment", "recruiting", "hiring",
    "partners", "partnerships", "events", "privacy", "legal", "compliance", "finance", "procurement",
    "enquire", "general", "reception", "customercare", "customerservice", "care", "feedback", "webmaster",
}


def _clean_email(raw: str) -> str | None:
    e = unquote(raw).strip().strip(".,;:<>()[]{}'\"").lower()
    if e.startswith("mailto:"):
        e = e[7:]
    e = e.split("?", 1)[0]
    if not EMAIL_RE.fullmatch(e):
        return None
    local, _, dom = e.rpartition("@")
    if dom.endswith(FILE_EXT) or dom in JUNK_EMAIL_DOMAINS or any(dom.endswith("." + j) for j in JUNK_EMAIL_DOMAINS):
        return None
    if local.startswith(("u003e", "x22", "%")) or ".." in e or local.endswith("."):
        return None
    if re.fullmatch(r"[0-9a-f]{16,}", local):  # hashes, e.g. sentry DSNs
        return None
    if re.fullmatch(r"no-?reply|do-?not-?reply|mailer-daemon|postmaster", local):
        return None
    if not _tld_ok(dom):  # e.g. "internally@company.through" from running text
        return None
    return e


def _tld_ok(domain: str) -> bool:
    from app.services.normalize import _extract

    return bool(_extract(domain).suffix)


def email_label(email: str) -> str:
    local = email.split("@", 1)[0]
    base = re.split(r"[._+-]", local)[0]
    return "generic" if base in GENERIC_LOCALS else "personal"


def decode_cfemail(encoded: str) -> str | None:
    """Decode Cloudflare's email obfuscation (data-cfemail hex string)."""
    try:
        key = int(encoded[:2], 16)
        return "".join(chr(int(encoded[i : i + 2], 16) ^ key) for i in range(2, len(encoded), 2))
    except (ValueError, IndexError):
        return None


def find_emails(tree: HTMLParser, text: str, page_url: str) -> list[Found]:
    out: dict[str, Found] = {}

    def add(raw: str | None, conf: float) -> None:
        if not raw:
            return
        e = _clean_email(raw)
        if e and (e not in out or out[e].confidence < conf):
            out[e] = Found("email", e, conf, page_url, email_label(e))

    for a in tree.css("a[href^='mailto:'], a[href^='MAILTO:']"):
        add(a.attributes.get("href"), 0.95)
    for n in tree.css("[data-cfemail]"):
        add(decode_cfemail(n.attributes.get("data-cfemail") or ""), 0.9)
    for n in tree.css("a[href*='/cdn-cgi/l/email-protection#']"):
        href = n.attributes.get("href") or ""
        add(decode_cfemail(href.rsplit("#", 1)[-1]), 0.9)
    for m in EMAIL_RE.finditer(text):
        add(m.group(1), 0.8)
    for m in OBFUSCATED_RE.finditer(text):
        dom = DOT_RE.sub(".", m.group(2)).replace(" ", "")
        add(f"{m.group(1)}@{dom}", 0.6)
    return list(out.values())


# ----------------------------------------------------------------------------- phones


def _fmt_phone(num: phonenumbers.PhoneNumber) -> tuple[str, str]:
    e164 = phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164)
    t = phonenumbers.number_type(num)
    label = {
        phonenumbers.PhoneNumberType.MOBILE: "mobile",
        phonenumbers.PhoneNumberType.FIXED_LINE: "landline",
        phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE: "phone",
        phonenumbers.PhoneNumberType.TOLL_FREE: "toll_free",
    }.get(t, "phone")
    return e164, label


def parse_phone(raw: str, region: str | None) -> tuple[str, str] | None:
    raw = unquote(raw).replace("tel:", "").replace("callto:", "").strip()
    if not raw or sum(c.isdigit() for c in raw) < 6:
        return None
    try:
        num = phonenumbers.parse(raw, (region or "").upper() or None)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(num):
        return None
    return _fmt_phone(num)


def find_phones(tree: HTMLParser, text: str, page_url: str, region: str | None) -> list[Found]:
    out: dict[str, Found] = {}
    for a in tree.css("a[href^='tel:'], a[href^='callto:'], a[href^='TEL:']"):
        p = parse_phone(a.attributes.get("href") or "", region)
        if p:
            out[p[0]] = Found("phone", p[0], 0.95, page_url, p[1])
    # free-text phone numbers: require "valid" leniency to keep false positives low
    reg = (region or "").upper() or None
    if reg or "+" in text:
        try:
            for m in phonenumbers.PhoneNumberMatcher(text[:200_000], reg, leniency=phonenumbers.Leniency.VALID):
                e164, label = _fmt_phone(m.number)
                if e164 not in out:
                    out[e164] = Found("phone", e164, 0.7, page_url, label)
        except Exception as e:  # pragma: no cover - libphonenumber edge cases
            log.debug("phone matcher failed on %s: %s", page_url, e)
    return list(out.values())


# ----------------------------------------------------------------------------- socials

SOCIAL_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("linkedin", re.compile(r"^https?://([a-z]{2,3}\.)?linkedin\.com/(company|in|school|showcase)/[^/?#\s]+", re.I)),
    ("facebook", re.compile(r"^https?://(www\.|m\.|web\.)?(facebook|fb)\.com/(?!sharer|share|dialog|plugins|tr\b|login|groups/?$)[^?#\s]+", re.I)),
    ("twitter", re.compile(r"^https?://(www\.|mobile\.)?(twitter|x)\.com/(?!intent|share|home|search|hashtag)[A-Za-z0-9_]{1,15}/?$", re.I)),
    ("instagram", re.compile(r"^https?://(www\.)?instagram\.com/(?!p/|explore|reel)[A-Za-z0-9_.]+/?", re.I)),
    ("youtube", re.compile(r"^https?://(www\.|m\.)?youtube\.com/(channel/|c/|user/|@)[^/?#\s]+", re.I)),
    ("github", re.compile(r"^https?://(www\.)?github\.com/[A-Za-z0-9-]+/?$", re.I)),
    ("tiktok", re.compile(r"^https?://(www\.)?tiktok\.com/@[^/?#\s]+", re.I)),
    ("whatsapp", re.compile(r"^https?://(wa\.me|api\.whatsapp\.com/send)[^\s]*", re.I)),
]


def classify_social(url: str) -> str | None:
    for name, pat in SOCIAL_PATTERNS:
        if pat.match(url):
            return name
    return None


def _canon_social(url: str) -> str:
    p = urlsplit(url)
    host = p.netloc.lower().removeprefix("www.").removeprefix("m.").removeprefix("mobile.")
    host = host.replace("fb.com", "facebook.com").replace("twitter.com", "x.com")
    return f"https://{host}{p.path.rstrip('/')}" if "wa.me" not in host else url


def find_socials(links: list[tuple[str, str]], page_url: str) -> list[Found]:
    out: dict[str, Found] = {}
    for url, _ in links:
        kind = classify_social(url)
        if kind:
            c = _canon_social(url)
            if kind == "linkedin" and "/in/" in c:
                kind = "linkedin_profile"  # an employee's profile, not the company page
            out.setdefault(c, Found("social", c, 0.9, page_url, kind))
    return list(out.values())


# ----------------------------------------------------------------------------- JSON-LD

ORG_TYPES = {
    "organization", "localbusiness", "corporation", "professionalservice", "store", "restaurant",
    "medicalorganization", "educationalorganization", "ngo", "hotel", "lodgingbusiness",
    "legalservice", "financialservice", "autodealer", "homeandconstructionbusiness", "itcompany",
    "softwarecompany", "travelagency", "realestateagent", "dentist", "physician", "attorney",
}


def _walk_jsonld(obj, acc: list[dict]) -> None:
    if isinstance(obj, list):
        for o in obj:
            _walk_jsonld(o, acc)
    elif isinstance(obj, dict):
        t = obj.get("@type")
        types = [t] if isinstance(t, str) else (t or [])
        if any(isinstance(x, str) and (x.lower() in ORG_TYPES or x.lower().endswith("business")) for x in types):
            acc.append(obj)
        for k in ("@graph", "publisher", "provider", "author", "brand", "mainEntity", "itemListElement"):
            if k in obj:
                _walk_jsonld(obj[k], acc)


def find_jsonld_orgs(tree: HTMLParser) -> list[dict]:
    acc: list[dict] = []
    for s in tree.css("script[type='application/ld+json']"):
        raw = s.text(deep=True) or ""
        try:
            data = json.loads(raw.strip().rstrip(";"))
        except (json.JSONDecodeError, ValueError):
            continue
        _walk_jsonld(data, acc)
    return acc


def format_address(addr) -> tuple[str | None, str | None, str | None]:
    """Return (full address, city, country) from a schema.org address value."""
    if isinstance(addr, list) and addr:
        addr = addr[0]
    if isinstance(addr, str):
        return addr.strip() or None, None, None
    if not isinstance(addr, dict):
        return None, None, None
    country = addr.get("addressCountry")
    if isinstance(country, dict):
        country = country.get("name") or country.get("@id")
    parts = [addr.get(k) for k in ("streetAddress", "addressLocality", "addressRegion", "postalCode")]
    parts.append(country)
    full = ", ".join(str(p).strip() for p in parts if p and str(p).strip())
    city = addr.get("addressLocality")
    return full or None, (str(city).strip() if city else None), (str(country).strip() if country else None)


# ----------------------------------------------------------------------------- page parsing

_WS = re.compile(r"\s+")


def visible_text(tree: HTMLParser) -> str:
    body = tree.body or tree.root
    if body is None:
        return ""
    clone = HTMLParser(body.html or "")
    for sel in ("script", "style", "noscript", "template", "svg", "iframe"):
        for n in clone.css(sel):
            n.decompose()
    # Keep block boundaries as newlines so per-line heuristics (people/roles) work.
    for n in clone.css("br, p, div, li, h1, h2, h3, h4, h5, h6, tr, td, section, article, footer, header, address, span"):
        if n.tag in ("br",):
            n.replace_with("\n")
    raw = clone.root.text(separator="\n") if clone.root else ""
    lines = [_WS.sub(" ", ln).strip() for ln in htmllib.unescape(raw).splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _meta(tree: HTMLParser, *names: str) -> str:
    for name in names:
        n = tree.css_first(f"meta[property='{name}']") or tree.css_first(f"meta[name='{name}']")
        if n and n.attributes.get("content"):
            return _WS.sub(" ", n.attributes["content"] or "").strip()
    return ""


def find_forms(tree: HTMLParser, page_url: str) -> list[Found]:
    for f in tree.css("form"):
        has_text = f.css_first("textarea") is not None
        has_email = f.css_first("input[type='email'], input[name*='mail']") is not None
        if has_text and has_email:
            return [Found("form", page_url, 0.9, page_url, "contact_form")]
    return []


CREDIT_RE = re.compile(r"\b(designed|developed|powered|built|made|hosted|maintained|website|site|theme)\s+by\b", re.I)


def parse_page(html: str, url: str, region: str | None) -> PageData:
    tree = HTMLParser(html)
    pd = PageData(url=url)
    t = tree.css_first("title")
    pd.title = _WS.sub(" ", t.text()).strip() if t else ""
    pd.site_name = _meta(tree, "og:site_name", "application-name")
    pd.description = _meta(tree, "description", "og:description", "twitter:description")
    h = tree.css_first("html")
    pd.lang = ((h.attributes.get("lang") or "") if h else "").split("-")[0].lower()[:10]

    links: list[tuple[str, str]] = []
    for a in tree.css("a[href]"):
        u = absolutize(url, a.attributes.get("href") or "")
        if u and u.startswith("http"):
            links.append((u, _WS.sub(" ", a.text() or "").strip()[:120]))
    pd.links = links

    pd.jsonld_orgs = find_jsonld_orgs(tree)
    pd.address_html = [_WS.sub(" ", n.text(separator=", ")).strip(" ,") for n in tree.css("address")][:3]
    pd.text = visible_text(tree)

    contacts = find_emails(tree, pd.text, url)
    contacts += find_phones(tree, pd.text, url, region)
    contacts += find_socials(links, url)
    contacts += find_forms(tree, url)
    for org in pd.jsonld_orgs:
        for e in _as_list(org.get("email")):
            ce = _clean_email(str(e))
            if ce:
                contacts.append(Found("email", ce, 0.95, url, email_label(ce)))
        for p in _as_list(org.get("telephone")):
            pp = parse_phone(str(p), region)
            if pp:
                contacts.append(Found("phone", pp[0], 0.95, url, pp[1]))
        for s in _as_list(org.get("sameAs")):
            k = classify_social(str(s))
            if k:
                contacts.append(Found("social", _canon_social(str(s)), 0.95, url, k))
    # Emails sitting in a "designed/developed/powered by" credit line belong to the web agency.
    credit_lines = [ln.lower() for ln in pd.text.splitlines() if CREDIT_RE.search(ln)]
    for f in contacts:
        if f.type == "email" and any(f.value in ln for ln in credit_lines):
            f.label = "third_party"
            f.confidence = min(f.confidence, 0.3)
    pd.contacts = contacts
    return pd


def _as_list(v) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


# ----------------------------------------------------------------------------- link discovery

PRIORITY_PATTERNS: list[tuple[int, re.Pattern]] = [
    (100, re.compile(r"contact|kontakt|contacto|contato|contatti|contactez|nous-contacter|get-in-touch|reach-us|impressum|imprint|legal-notice|mentions-legales|aviso-legal|お問い合わせ|联系", re.I)),
    (80, re.compile(r"about|ueber-uns|uber-uns|über-uns|a-propos|quienes-somos|sobre|chi-siamo|over-ons|who-we-are|company|our-story|会社概要|关于", re.I)),
    (70, re.compile(r"team|leadership|management|people|staff|founders|equipo|equipe|unser-team|board|directors", re.I)),
    (40, re.compile(r"services|solutions|what-we-do|products|locations|offices|branches", re.I)),
]
SKIP_LINK = re.compile(
    r"\.(pdf|jpe?g|png|gif|zip|docx?|xlsx?|pptx?|mp4|mp3|svg|webp)(\?|$)|/(wp-admin|wp-login|cart|checkout|login|signin|signup|register|account|feed|tag|category|author|page/\d+)(/|$)|[?&](replytocom|share)=",
    re.I,
)


def candidate_pages(links: list[tuple[str, str]], domain: str, limit: int) -> list[str]:
    scored: dict[str, int] = {}
    for u, text in links:
        if not same_site(u, domain) or SKIP_LINK.search(u):
            continue
        path = urlsplit(u).path.lower()
        hay = f"{path} {text.lower()}"
        score = 0
        for pts, pat in PRIORITY_PATTERNS:
            if pat.search(hay):
                score = max(score, pts)
        if score:
            score -= path.count("/")  # prefer shallow pages
            key = u.rstrip("/")
            scored[key] = max(scored.get(key, -999), score)
    return [u for u, _ in sorted(scored.items(), key=lambda kv: -kv[1])][:limit]


# ----------------------------------------------------------------------------- name guess

_TITLE_SPLIT = re.compile(r"\s+[|\-–—:·•»]\s+")
_GENERIC_TITLE = re.compile(r"^(home|homepage|welcome|index|startseite|inicio|accueil|official site|official website)$", re.I)


def guess_company_name(pages: list[PageData], domain: str) -> str | None:
    for p in pages:
        for org in p.jsonld_orgs:
            n = org.get("name")
            if isinstance(n, str) and 1 < len(n.strip()) < 120:
                return n.strip()
    for p in pages:
        if p.site_name and len(p.site_name) < 120:
            return p.site_name
    if pages and pages[0].title:
        parts = [x.strip() for x in _TITLE_SPLIT.split(pages[0].title) if x.strip()]
        parts = [x for x in parts if not _GENERIC_TITLE.match(x)]
        if parts:
            # prefer the segment that resembles the domain label
            label = domain.split(".")[0].replace("-", "").lower()
            for x in parts:
                if label and label[:5] in x.replace(" ", "").lower():
                    return x[:120]
            return min(parts, key=len)[:120]
    return None


def node_text(n: Node | None) -> str:  # pragma: no cover - small helper
    return _WS.sub(" ", n.text()).strip() if n else ""
