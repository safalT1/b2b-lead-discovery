"""Rule-based detection of named people and their roles on team / about pages.

Uses spaCy NER when installed (optional); otherwise falls back to regex heuristics.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

log = logging.getLogger(__name__)

ROLE_WORDS = (
    r"Chief Executive Officer|Chief Technology Officer|Chief Operating Officer|Chief Financial Officer|"
    r"Chief Marketing Officer|Chief [A-Z][a-z]+ Officer|CEO|CTO|COO|CFO|CMO|CIO|CISO|CPO|"
    r"Co-?Founder|Founder|Owner|President|Vice President|VP(?: of)?(?: [A-Z][A-Za-z&]+){0,3}|"
    r"Managing Director|Managing Partner|Executive Director|Director(?: of)?(?: [A-Z][A-Za-z&]+){0,3}|"
    r"Head of(?: [A-Z][A-Za-z&]+){1,3}|General Manager|(?:Sales|Marketing|Project|Product|Office|Business Development|Operations|HR|Account) Manager|"
    r"Partner|Chairman|Chairperson|Principal|Geschäftsführer(?:in)?|Inhaber(?:in)?|Gérant|Directeur(?: Général)?|Fundador(?:a)?|Gerente|Diretor(?:a)?|Amministratore Delegato"
)
ROLE_RE = re.compile(rf"\b({ROLE_WORDS})\b")
# 2-4 capitalised words (Unicode aware), allowing particles like "van", "de", "bin"
NAME_RE = re.compile(
    r"^(?:(?:Dr|Mr|Mrs|Ms|Prof|Er)\.?\s+)?"
    r"([A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’\-]+(?:\s+(?:van|von|de|da|del|der|bin|al|la|le|di)?\s*[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’\-]+){1,3})$"
)
INLINE_RE = re.compile(
    rf"(?:^|[\s(])((?:[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’\-]+\s+){{1,3}}[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’\-]+)\s*[,\-–—|:]\s*({ROLE_WORDS})\b"
)
STOP_NAMES = {
    "our team", "meet the", "contact us", "about us", "read more", "learn more", "privacy policy",
    "terms of", "all rights", "follow us", "get in", "call us", "find us", "our story", "our people",
    "join us", "managing director", "board of", "head office", "united states", "united kingdom",
    "new york", "san francisco", "los angeles", "hong kong", "south africa", "new zealand",
}


@dataclass
class PersonHit:
    name: str
    role: str | None
    source_url: str


NOT_FIRST_WORDS = {
    "our", "the", "your", "we", "meet", "about", "global", "contact", "join", "why", "how", "what", "all",
    "view", "read", "see", "more", "latest", "featured", "board", "team", "leadership", "management", "executive",
    "company", "services", "solutions", "products", "news", "careers", "office", "head", "chief", "senior",
}


def _valid_name(name: str) -> bool:
    low = name.lower()
    if low.split()[0] in NOT_FIRST_WORDS:
        return False
    if any(low.startswith(s) or s in low for s in STOP_NAMES):
        return False
    if ROLE_RE.fullmatch(name):
        return False
    words = name.split()
    return 2 <= len(words) <= 4 and all(len(w) >= 2 for w in words) and len(name) <= 60


def find_people(text: str, source_url: str, limit: int = 25) -> list[PersonHit]:
    hits: dict[str, PersonHit] = {}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    # 1) "Jane Doe, CEO" / "Jane Doe – Founder" on a single line
    for ln in lines:
        for m in INLINE_RE.finditer(ln):
            name, role = m.group(1).strip(), m.group(2).strip()
            if _valid_name(name):
                hits.setdefault(name, PersonHit(name, role, source_url))

    # 2) Name on one line, role on the next (typical team card layout), or the reverse.
    for i, ln in enumerate(lines):
        if len(ln) > 60:
            continue
        nm = NAME_RE.match(ln)
        if not nm or not _valid_name(nm.group(1)):
            continue
        name = nm.group(1)
        for j in (i + 1, i - 1):
            if 0 <= j < len(lines) and len(lines[j]) <= 80:
                rm = ROLE_RE.search(lines[j])
                if rm:
                    hits.setdefault(name, PersonHit(name, rm.group(1), source_url))
                    break

    # 3) Optional spaCy pass to confirm/extend (only if model is available)
    nlp = _spacy()
    if nlp is not None and len(hits) < limit:
        try:
            doc = nlp(text[:50_000])
            for ent in doc.ents:
                if ent.label_ in ("PER", "PERSON"):
                    name = ent.text.strip()
                    window = text[ent.end_char : ent.end_char + 80]
                    rm = ROLE_RE.search(window)
                    if rm and _valid_name(name):
                        hits.setdefault(name, PersonHit(name, rm.group(1), source_url))
        except Exception as e:  # pragma: no cover
            log.debug("spaCy NER failed: %s", e)

    return list(hits.values())[:limit]


_NLP = None
_NLP_TRIED = False


def _spacy():  # pragma: no cover - optional dependency
    global _NLP, _NLP_TRIED
    if _NLP_TRIED:
        return _NLP
    _NLP_TRIED = True
    try:
        import spacy

        for model in ("xx_ent_wiki_sm", "en_core_web_sm"):
            try:
                _NLP = spacy.load(model)
                break
            except OSError:
                continue
    except ImportError:
        _NLP = None
    return _NLP
