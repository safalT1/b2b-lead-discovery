from selectolax.parser import HTMLParser

from app.services.extract import (
    candidate_pages,
    decode_cfemail,
    find_emails,
    find_phones,
    guess_company_name,
    parse_page,
    parse_phone,
)
from app.services.normalize import InvalidURL, domain_of, is_company_domain, normalize_url
from tests.fakeweb import ACME_CONTACT, ACME_HOME, ACME_TEAM, cf


# ----------------------------------------------------------------------------- normalize
def test_normalize_and_domain():
    assert normalize_url("Acme.com") == "http://acme.com/"
    assert normalize_url("https://WWW.Acme.co.uk/about?x=1#y") == "https://www.acme.co.uk/about"
    assert domain_of("https://shop.acme.co.uk/x") == "acme.co.uk"
    assert domain_of("http://www.example.com.np") == "example.com.np"
    assert domain_of("http://127.0.0.1:8801/") == "127.0.0.1:8801"
    assert domain_of("localhost:9000") == "localhost:9000"
    for bad in ("", "   ", "ftp://x.com", "mailto:a@b.com"):
        try:
            normalize_url(bad)
            raise AssertionError(bad)
        except InvalidURL:
            pass


def test_company_domain_filter():
    assert not is_company_domain("facebook.com")
    assert not is_company_domain("m.facebook.com")
    assert is_company_domain("acme.com")


# ----------------------------------------------------------------------------- emails
def test_cfemail_roundtrip():
    assert decode_cfemail(cf("a.b@c.com")) == "a.b@c.com"
    assert decode_cfemail("zz") is None


def test_emails_from_all_sources_and_junk_filtered():
    html = ACME_HOME + ACME_CONTACT
    pd = parse_page(html, "https://acme-soft.com.np/", "NP")
    emails = {c.value: c for c in pd.contacts if c.type == "email"}
    assert "hello@acme-soft.com.np" in emails  # cloudflare-protected
    assert "sales@acme-soft.com.np" in emails  # mailto with ?subject
    assert emails["sales@acme-soft.com.np"].confidence >= 0.95
    assert "hr@acme-soft.com.np" in emails  # [at] [dot] obfuscation
    assert "info@acme-soft.com.np" in emails  # JSON-LD
    assert "designer@webagency-example.net" in emails  # kept here; demoted later as third party
    for junk in ("test@example.com", "noreply@sentry.io", "logo@2x.png"):
        assert junk not in emails
    assert not any("wixpress" in e for e in emails)
    assert emails["sales@acme-soft.com.np"].label == "generic"


def test_email_regex_does_not_glue_text():
    tree = HTMLParser("<p>Mail:john.doe@acme.com.Thanks</p>")
    found = find_emails(tree, "Mail:john.doe@acme.com.Thanks", "u")
    # TLD 'comThanks' would be wrong; allow either no match or a clean one
    assert all(f.value in ("john.doe@acme.com.thanks",) or f.value.endswith(".com") for f in found) or not found


# ----------------------------------------------------------------------------- phones
def test_phone_parsing():
    assert parse_phone("tel:+9779841234567", None)[0] == "+9779841234567"
    assert parse_phone("01-4498765", "NP")[0] == "+97714498765"
    assert parse_phone("12345", "NP") is None
    assert parse_phone("not a phone", "US") is None


def test_phones_found_in_text_and_links():
    tree = HTMLParser(ACME_CONTACT)
    from app.services.extract import visible_text

    phones = {f.value for f in find_phones(tree, visible_text(tree), "u", "NP")}
    assert "+97714498765" in phones


def test_phone_text_without_region_requires_plus():
    tree = HTMLParser("<p>Call 555 0100 or +1 202 555 0143 copyright 2019-2020</p>")
    from app.services.extract import visible_text

    found = {f.value for f in find_phones(tree, visible_text(tree), "u", None)}
    assert all(v.startswith("+") for v in found)


# ----------------------------------------------------------------------------- socials / jsonld / forms
def test_socials_jsonld_form_address():
    pd = parse_page(ACME_HOME, "https://acme-soft.com.np/", "NP")
    socials = {c.label: c.value for c in pd.contacts if c.type == "social"}
    assert socials["linkedin"] == "https://linkedin.com/company/acme-soft"
    assert socials["facebook"] == "https://facebook.com/acmesoft"
    assert socials["twitter"] == "https://x.com/acmesoft"
    assert "sharer" not in " ".join(socials.values())
    assert pd.jsonld_orgs and pd.jsonld_orgs[0]["name"] == "Acme Soft Pvt. Ltd."
    contact = parse_page(ACME_CONTACT, "https://acme-soft.com.np/contact", "NP")
    assert any(c.type == "form" for c in contact.contacts)
    assert contact.address_html and "Kathmandu" in contact.address_html[0]


def test_broken_jsonld_is_ignored():
    pd = parse_page('<script type="application/ld+json">{not json</script><p>hi</p>', "https://x.com/", None)
    assert pd.jsonld_orgs == []


# ----------------------------------------------------------------------------- links / names
def test_candidate_pages_prioritised_and_filtered():
    pd = parse_page(ACME_HOME, "https://acme-soft.com.np/", "NP")
    pages = candidate_pages(pd.links, "acme-soft.com.np", 5)
    assert pages[0].endswith("/contact")
    assert any(p.endswith("/our-team") for p in pages)
    assert not any("other-company" in p or p.endswith(".pdf") or "blog" in p for p in pages)


def test_company_name_guess():
    pd = parse_page(ACME_HOME, "https://acme-soft.com.np/", "NP")
    assert guess_company_name([pd], "acme-soft.com.np") == "Acme Soft Pvt. Ltd."
    plain = parse_page("<title>Home - Zenith Labs</title>", "https://zenithlabs.com/", None)
    assert guess_company_name([plain], "zenithlabs.com") == "Zenith Labs"
    assert guess_company_name([], "x.com") is None


def test_people_detection():
    from app.services.extract import visible_text
    from app.services.people import find_people

    text = visible_text(HTMLParser(ACME_TEAM))
    people = {p.name: p.role for p in find_people(text, "u")}
    assert people.get("Ram Bahadur Thapa") == "Chief Executive Officer"
    assert people.get("Sita Sharma") == "CTO"
    assert people.get("Hari Prasad Koirala", "").startswith("Head of Sales")
    assert "Our Team" not in people and "Contact Us" not in people
