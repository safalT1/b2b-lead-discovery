"""Industry classification, technology detection and sales-opportunity signals."""
from __future__ import annotations

import re
from datetime import datetime

# ----------------------------------------------------------------------------- industry

INDUSTRY_KEYWORDS: dict[str, list[str]] = {
    # Specific phrases only: single generic words ("shop", "construction", "tour") caused false matches
    # on real sites, e.g. "Site Under Construction" -> Construction.
    "IT & Software": ["software", "web development", "app development", "it services", "saas", "cloud computing",
                      "cloud solutions", "devops", "erp", "crm", "cyber security", "cybersecurity", "it solutions",
                      "digital transformation", "mobile app", "website development", "it company", "it outsourcing",
                      "artificial intelligence", "machine learning", "ai solutions", "ai products", "data science",
                      "data labeling", "data annotation", "computer vision", "software engineering", "fintech",
                      "digital payments", "mobile banking", "qa testing", "ui/ux", "product engineering"],
    "Marketing & Advertising": ["digital marketing", "seo services", "advertising agency", "branding agency",
                                "social media marketing", "marketing agency", "creative agency", "pr agency",
                                "content marketing", "performance marketing"],
    "Finance & Accounting": ["accounting firm", "bookkeeping", "audit services", "tax consulting", "chartered accountants",
                             "financial services", "commercial bank", "insurance company", "investment banking",
                             "wealth management", "microfinance"],
    "Healthcare": ["hospital", "clinic", "healthcare services", "medical center", "dental clinic", "pharmacy",
                   "physiotherapy", "diagnostic center", "patients"],
    "Education": ["school", "college", "university", "academy", "training institute", "online courses", "e-learning",
                  "admissions open", "students"],
    "Hospitality & Travel": ["hotel", "resort", "travel agency", "tour operator", "trekking", "restaurant",
                             "book your stay", "homestay", "tours and travels"],
    "Retail & E-commerce": ["online store", "e-commerce store", "ecommerce store", "add to cart", "shop now",
                            "free shipping", "boutique"],
    "Manufacturing & Industrial": ["manufacturing", "manufacturer", "factory", "industrial products", "machinery",
                                   "fabrication", "production plant"],
    "Construction & Real Estate": ["construction company", "construction services", "civil engineering", "real estate",
                                   "property for sale", "architecture firm", "interior design", "builders", "contractors"],
    "Legal": ["law firm", "lawyers", "attorneys", "legal services", "advocates", "solicitors"],
    "Logistics & Transport": ["logistics", "freight forwarding", "shipping company", "courier service", "cargo",
                              "supply chain"],
    "Consulting": ["management consulting", "consultancy services", "business consulting", "advisory services"],
    "Non-profit": ["ngo", "non-profit", "nonprofit", "charity", "donate now"],
}


def classify_industry(text: str, hint: str | None = None, headline: str = "") -> str | None:
    """Keyword vote. `headline` (title, meta description, H1) counts 3x: it says what the company *is*,
    while body text also mentions clients and partners."""
    low, head = text.lower(), headline.lower()
    scores: dict[str, int] = {}
    for ind, kws in INDUSTRY_KEYWORDS.items():
        n = 0
        for k in kws:
            pat = r"\b" + re.escape(k) + r"\b"
            n += len(re.findall(pat, low)) + 3 * len(re.findall(pat, head))
        if n:
            scores[ind] = n
    if hint and hint in scores:
        scores[hint] = int(scores[hint] * 1.5) + 2
    if not scores:
        return None
    best, n = max(scores.items(), key=lambda kv: kv[1])
    return best if n >= 3 else None


# ----------------------------------------------------------------------------- tech detection

# (name, category, regex applied to html, optional header name, header regex)
TECH_FINGERPRINTS: list[tuple[str, str, str | None, str | None, str | None]] = [
    ("WordPress", "cms", r"wp-content/|wp-includes/|<meta name=\"generator\" content=\"WordPress", None, None),
    ("WooCommerce", "ecommerce", r"woocommerce", None, None),
    ("Shopify", "ecommerce", r"cdn\.shopify\.com|Shopify\.theme", "x-shopify-stage", r".+"),
    ("Wix", "cms", r"static\.wixstatic\.com|wix-code|_wixCIDX", "x-wix-request-id", r".+"),
    ("Squarespace", "cms", r"static1\.squarespace\.com|squarespace-cdn", None, None),
    ("Webflow", "cms", r"webflow\.(js|css)|data-wf-page", None, None),
    ("Joomla", "cms", r"/media/jui/|content=\"Joomla", None, None),
    ("Drupal", "cms", r"Drupal\.settings|/sites/default/files/|content=\"Drupal", "x-generator", r"Drupal"),
    ("Magento", "ecommerce", r"Mage\.Cookies|/static/frontend/|mage/cookies", None, None),
    ("PrestaShop", "ecommerce", r"prestashop", None, None),
    ("Next.js", "framework", r"/_next/static/|__NEXT_DATA__", "x-powered-by", r"Next\.js"),
    ("Nuxt", "framework", r"/_nuxt/|__NUXT__", None, None),
    ("React", "framework", r"data-reactroot|react-dom(\.production)?\.min\.js", None, None),
    ("Vue.js", "framework", r"vue(\.runtime)?(\.min)?\.js|data-v-[0-9a-f]{8}", None, None),
    ("Angular", "framework", r"ng-version=|angular(\.min)?\.js", None, None),
    ("Laravel", "backend", r"laravel_session", "set-cookie", r"laravel_session"),
    ("PHP", "backend", None, "x-powered-by", r"PHP"),
    ("ASP.NET", "backend", r"__VIEWSTATE", "x-powered-by", r"ASP\.NET"),
    ("jQuery", "library", r"jquery[.-]?(\d[\d.]*)?(\.min)?\.js", None, None),
    ("Bootstrap", "library", r"bootstrap(\.min)?\.(css|js)", None, None),
    ("Tailwind CSS", "library", r"tailwindcss|tailwind\.min\.css|cdn\.tailwindcss\.com", None, None),
    ("Google Analytics", "analytics", r"google-analytics\.com/|gtag\(|googletagmanager\.com/gtag", None, None),
    ("Google Tag Manager", "analytics", r"googletagmanager\.com/gtm\.js", None, None),
    ("Meta Pixel", "analytics", r"connect\.facebook\.net/.+/fbevents\.js", None, None),
    ("Hotjar", "analytics", r"static\.hotjar\.com", None, None),
    ("HubSpot", "marketing", r"js\.hs-scripts\.com|hs-analytics", None, None),
    ("Mailchimp", "marketing", r"list-manage\.com|chimpstatic\.com", None, None),
    ("Intercom", "chat", r"widget\.intercom\.io", None, None),
    ("Tawk.to", "chat", r"embed\.tawk\.to", None, None),
    ("WhatsApp Chat", "chat", r"wa\.me/|api\.whatsapp\.com", None, None),
    ("Cloudflare", "cdn", r"cdn-cgi/", "server", r"cloudflare"),
    ("Nginx", "server", None, "server", r"nginx"),
    ("Apache", "server", None, "server", r"apache"),
    ("LiteSpeed", "server", None, "server", r"litespeed"),
    ("Google reCAPTCHA", "security", r"google\.com/recaptcha", None, None),
]
_COMPILED = [
    (n, c, re.compile(h, re.I) if h else None, hn, re.compile(hr, re.I) if hr else None)
    for n, c, h, hn, hr in TECH_FINGERPRINTS
]
JQUERY_VER = re.compile(r"jquery[.-]?(\d)\.(\d+)", re.I)


def detect_tech(html: str, headers: dict[str, str]) -> list[str]:
    found: list[str] = []
    for name, _cat, hre, hname, hval in _COMPILED:
        hit = bool(hre and hre.search(html))
        if not hit and hname and hval:
            value = headers.get(hname)
            hit = bool(value) and bool(hval.search(value or ""))
        if hit:
            found.append(name)
    return found


def find_opportunities(
    *, html: str, has_ssl: bool | None, response_time_ms: int | None, tech: list[str],
    has_contact_form: bool, has_email: bool, slow_ms: int,
) -> list[str]:
    """Signals that the company may need web/IT services - useful talking points for sales."""
    ops: list[str] = []
    low = html.lower()
    if has_ssl is False:
        ops.append("No HTTPS / SSL certificate")
    if response_time_ms is not None and response_time_ms > slow_ms:
        ops.append(f"Slow website ({response_time_ms / 1000:.1f}s load)")
    if 'name="viewport"' not in low and "name='viewport'" not in low:
        ops.append("Not mobile-friendly (no viewport meta tag)")
    m = JQUERY_VER.search(html)
    if m and int(m.group(1)) < 3:
        ops.append(f"Outdated jQuery {m.group(1)}.{m.group(2)}")
    if not any(t in tech for t in ("Google Analytics", "Google Tag Manager", "Meta Pixel", "Hotjar")):
        ops.append("No analytics tracking detected")
    years = [int(y) for y in re.findall(r"(?:©|&copy;|copyright)\s*(?:\d{4}\s*[-–]\s*)?(20\d{2}|19\d{2})", low)]
    if years and max(years) < datetime.now().year - 2:
        ops.append(f"Stale website (copyright {max(years)})")
    if not has_contact_form and not has_email:
        ops.append("No visible contact email or form")
    if "Wix" in tech or "Squarespace" in tech:
        ops.append("Site builder platform (possible upgrade to custom site)")
    return ops
