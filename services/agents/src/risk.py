"""Risk-blocker and duplicate-product detection from retrieved KB evidence (rule based, cites evidence).

* risk_blocker      - evidence about lawsuits, bans, fines or platform-terms violations that is about the
                      same thing the idea does (shared key terms), or an idea that breaks platform terms.
* duplicate_product - a *named* product that evidence describes as an existing solution/alternative covering
                      what the idea proposes. M11 only fails the duplicate gate if differentiation is < 3.0.
"""

from __future__ import annotations

import re
from typing import Any

from ideon_schemas import EvidenceItem

from .critic import content_tokens
from .features import product_names
from .generators import INCUMBENT_CUES

RISK_CUES = (
    "lawsuit",
    "sued",
    "cease and desist",
    "banned",
    "illegal",
    "violates terms",
    "violating terms",
    "terms of service violation",
    "gdpr fine",
    "fined",
    "shut down by",
    "shut down after",
    "regulator",
    "privacy violation",
    "copyright infringement",
)
PLATFORM_SCRAPE_RX = re.compile(
    r"(?i)\b(scrap\w*|crawl\w*|harvest\w*)\b.{0,60}\b(linkedin|instagram|facebook|twitter|tiktok)\b"
    r"|\b(linkedin|instagram|facebook|twitter|tiktok)\b.{0,60}\b(scrap\w*|crawl\w*|harvest\w*)\b"
)
SENSITIVE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?i)\b(diagnos\w+|prescrib\w+|treatment plan)\b.{0,60}\b(patient|medical|disease)\w*"),
        "Medical diagnosis or treatment advice requires regulatory approval",
    ),
    (
        re.compile(r"(?i)\b(facial recognition|face recognition|biometric identification)\b"),
        "Biometric identification raises privacy-law and consent blockers",
    ),
    (
        re.compile(r"(?i)\b(children|kids|minors)\b.{0,60}\b(personal data|tracking|profiling)\b"),
        "Collecting children's personal data triggers COPPA/GDPR-K obligations",
    ),
)


def detect_risk(idea_text: str, evidence: list[EvidenceItem]) -> dict[str, Any]:
    idea_tokens = content_tokens(idea_text)
    match = PLATFORM_SCRAPE_RX.search(idea_text)
    if match:
        return {
            "risk_blocker": (
                f"Platform terms violation: the idea scrapes a closed platform ('{match.group(0)[:80]}')"
            ),
            "evidence_ids": [],
            "source": "idea_text",
        }
    for pattern, reason in SENSITIVE_RULES:
        if pattern.search(idea_text):
            return {"risk_blocker": reason, "evidence_ids": [], "source": "idea_text"}
    for ev in evidence:
        quote = ev.quote.lower()
        if any(cue in quote for cue in RISK_CUES) and len(idea_tokens & content_tokens(ev.quote)) >= 2:
            return {
                "risk_blocker": f"Evidence of legal/platform risk: {ev.quote[:140]}",
                "evidence_ids": [ev.evidence_id],
                "source": "evidence",
            }
    return {"risk_blocker": None, "evidence_ids": [], "source": "none"}


def detect_duplicate(idea_text: str, evidence: list[EvidenceItem]) -> dict[str, Any]:
    """Named existing product that evidence says already covers the idea (needs >= 2 shared key terms)."""
    idea_tokens = content_tokens(idea_text)
    best: tuple[int, str, str] | None = None
    for ev in evidence:
        if not any(cue in ev.quote.lower() for cue in INCUMBENT_CUES):
            continue
        names = product_names(ev.quote)
        if not names:
            continue
        shared = len(idea_tokens & (content_tokens(ev.quote) - content_tokens(" ".join(names))))
        if shared >= 2 and (best is None or shared > best[0]):
            best = (shared, names[0], ev.evidence_id)
    if best is None:
        return {"duplicate_product": None, "evidence_ids": []}
    return {"duplicate_product": best[1], "evidence_ids": [best[2]]}


def scan(idea_text: str, evidence: list[EvidenceItem]) -> dict[str, Any]:
    risk = detect_risk(idea_text, evidence)
    dup = detect_duplicate(idea_text, evidence)
    return {
        "risk_blocker": risk["risk_blocker"],
        "risk_evidence_ids": risk["evidence_ids"],
        "risk_source": risk["source"],
        "duplicate_product": dup["duplicate_product"],
        "duplicate_evidence_ids": dup["evidence_ids"],
        "method": "rule-based",
    }
