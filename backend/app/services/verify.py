"""Email deliverability checks (syntax + MX). SMTP probing is intentionally not done:
it is unreliable, often blocked on port 25, and can get your IP blacklisted."""
from __future__ import annotations

from functools import lru_cache

import dns.exception
import dns.resolver
from email_validator import EmailNotValidError, validate_email

from app.config import get_settings

DISPOSABLE = {
    "mailinator.com", "10minutemail.com", "guerrillamail.com", "tempmail.com", "yopmail.com",
    "trashmail.com", "getnada.com", "dispostable.com", "sharklasers.com", "temp-mail.org",
}
FREE_PROVIDERS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "live.com", "icloud.com", "aol.com",
    "proton.me", "protonmail.com", "gmx.com", "gmx.de", "web.de", "mail.ru", "yandex.ru", "qq.com",
    "163.com", "rediffmail.com", "zoho.com",
}


@lru_cache(maxsize=10_000)
def has_mx(domain: str) -> bool | None:
    """True/False if we got a definite answer, None if DNS failed (unknown)."""
    s = get_settings()
    resolver = dns.resolver.Resolver()
    resolver.lifetime = s.dns_timeout
    try:
        answers = resolver.resolve(domain, "MX")
        return any(str(r.exchange).strip(".") for r in answers)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        try:  # RFC 5321: fall back to A record
            resolver.resolve(domain, "A")
            return True
        except dns.exception.DNSException:
            return False
    except dns.exception.DNSException:
        return None


def verify_email(email: str, *, check_dns: bool | None = None) -> tuple[bool | None, str]:
    """Return (verified, note). verified=None means 'could not determine'."""
    s = get_settings()
    check_dns = s.verify_email_mx if check_dns is None else check_dns
    try:
        v = validate_email(email, check_deliverability=False)
    except EmailNotValidError as e:
        return False, f"invalid syntax: {str(e)[:80]}"
    domain = v.domain.lower()
    if domain in DISPOSABLE:
        return False, "disposable domain"
    note = "free mailbox provider" if domain in FREE_PROVIDERS else "syntax ok"
    if not check_dns:
        return None, note
    mx = has_mx(domain)
    if mx is None:
        return None, note + "; dns lookup failed"
    if not mx:
        return False, "domain has no mail server (MX)"
    return True, note + "; mx ok"
