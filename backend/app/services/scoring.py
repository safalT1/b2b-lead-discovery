"""Lead scoring (0-100). Transparent and rule-based so sales can see *why* a lead scored high."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ScoreInput:
    site_status: str
    has_verified_email: bool
    has_any_email: bool
    has_generic_email: bool
    has_phone: bool
    has_social: bool
    has_contact_form: bool
    people_count: int
    has_address: bool
    industry_match: bool  # matches campaign target
    opportunities: int
    has_name: bool


WEIGHTS = {
    "verified_email": 25,
    "email_unverified": 12,
    "phone": 15,
    "decision_makers": 12,
    "industry_match": 12,
    "opportunities": 12,  # up to, 4 per signal
    "contact_form": 5,
    "social": 5,
    "address": 4,
    "name": 3,
    "site_live": 7,
}


def score_lead(i: ScoreInput) -> tuple[int, dict[str, int]]:
    b: dict[str, int] = {}
    if i.site_status in ("down", "parked"):
        # Not reachable as a business website - keep visible but low priority.
        b["site_unreachable"] = 0
    elif i.site_status in ("live", "redirect"):
        b["site_live"] = WEIGHTS["site_live"]
    if i.has_verified_email:
        b["verified_email"] = WEIGHTS["verified_email"]
    elif i.has_any_email:
        b["email_unverified"] = WEIGHTS["email_unverified"]
    if i.has_phone:
        b["phone"] = WEIGHTS["phone"]
    if i.people_count:
        b["decision_makers"] = min(WEIGHTS["decision_makers"], 6 + 3 * i.people_count)
    if i.industry_match:
        b["industry_match"] = WEIGHTS["industry_match"]
    if i.opportunities:
        b["opportunities"] = min(WEIGHTS["opportunities"], 4 * i.opportunities)
    if i.has_contact_form:
        b["contact_form"] = WEIGHTS["contact_form"]
    if i.has_social:
        b["social"] = WEIGHTS["social"]
    if i.has_address:
        b["address"] = WEIGHTS["address"]
    if i.has_name:
        b["name"] = WEIGHTS["name"]
    total = sum(b.values())
    if i.site_status in ("down", "parked"):
        total = min(total, 20)
    return max(0, min(100, total)), b
