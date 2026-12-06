"""Computed features for the M9 scorers: derived from retrieved evidence, niches and the student profile."""

from __future__ import annotations

import re
from typing import Any

from ideon_schemas import EvidenceItem, StudentProfile

from .generators import COMPLAINT_CUES, INCUMBENT_CUES

Feature = float | int | str | bool

TECH_TERMS = (
    "python",
    "javascript",
    "typescript",
    "react",
    "vue",
    "node",
    "java",
    "golang",
    "rust",
    "sql",
    "postgres",
    "docker",
    "kubernetes",
    "machine learning",
    "pytorch",
    "tensorflow",
    "nlp",
    "llm",
    "fastapi",
    "django",
    "flask",
    "swift",
    "kotlin",
    "flutter",
    "aws",
    "graphql",
    "redis",
)
RISK_TERMS = (
    "personal data",
    "pii",
    "scrape",
    "scraping",
    "crawl",
    "medical",
    "health",
    "payment",
    "financial",
    "children",
    "minors",
    "facial",
    "biometric",
    "gdpr",
    "copyright",
    "terms of service",
    "password",
    "credit card",
)
_NAME_RX = re.compile(r"(?<![.!?]\s)(?<!^)\b([A-Z][a-zA-Z0-9]{2,})\b")
_COMMON_CAPS = {
    "The",
    "This",
    "That",
    "These",
    "Those",
    "Users",
    "Teams",
    "CI",
    "API",
    "GitHub",
    "Hacker",
    "News",
    "Reddit",
    "Open",
    "Some",
    "Many",
    "Most",
}


_LEADING_NAME_RX = re.compile(
    r"^([A-Z][a-zA-Z0-9]{2,})\s+"
    r"(?:is|was|already|offers|provides|does|has|can|lets|covers|supports|solves)\b"
)


def product_names(quote: str) -> list[str]:
    """Capitalised product-like names in a quote (sentence-initial words only count before a verb cue)."""
    names = [n for n in _NAME_RX.findall(quote) if n not in _COMMON_CAPS]
    lead = _LEADING_NAME_RX.match(quote.strip())
    if lead and lead.group(1) not in _COMMON_CAPS and lead.group(1) not in names:
        names.insert(0, lead.group(1))
    return names


def _contains(text: str, term: str) -> bool:
    return re.search(rf"\b{re.escape(term)}", text) is not None


def required_skills(idea_text: str) -> list[str]:
    lowered = idea_text.lower()
    return [t for t in TECH_TERMS if _contains(lowered, t)]


def skill_match(idea_text: str, profile: StudentProfile) -> tuple[float, list[str], list[str]]:
    """(fraction of the idea's required skills the student has, required, missing)."""
    required = required_skills(idea_text)
    have = [s.lower() for s in profile.skills]
    missing = [r for r in required if not any(r in h or h in r for h in have)]
    if not required:
        return 0.5, required, missing  # nothing detectable: neutral, not a pass
    return round((len(required) - len(missing)) / len(required), 2), required, missing


def trend_growth(
    idea_text: str, evidence: list[EvidenceItem], niches: list[dict[str, Any]]
) -> tuple[float, str]:
    """trend_slope of the niche that best matches the idea (name appears in idea text/evidence)."""
    haystack = (idea_text + " " + " ".join(e.quote for e in evidence)).lower()
    best: dict[str, Any] | None = None
    best_hits = 0
    for niche in niches:
        name = str(niche.get("name", "")).lower()
        if not name:
            continue
        hits = haystack.count(name)
        if hits > best_hits:
            best, best_hits = niche, hits
    if best is None:
        return 0.0, "unmatched"
    return float(best.get("trend_slope", 0.0)), str(best.get("trend_status", "flat"))


def competitors(evidence: list[EvidenceItem]) -> tuple[int, list[str]]:
    """Named products/competitors mentioned in evidence that talks about alternatives or incumbents."""
    names: list[str] = []
    cue_cards: set[str] = set()
    for e in evidence:
        if any(cue in e.quote.lower() for cue in INCUMBENT_CUES):
            cue_cards.add(e.card_id)
            for name in product_names(e.quote):
                if name not in names:
                    names.append(name)
    return max(len(cue_cards), len(names)), names


def compute_features(
    *,
    idea_text: str,
    profile: StudentProfile,
    evidence: list[EvidenceItem],
    estimated_hours: float,
    niches: list[dict[str, Any]],
) -> dict[str, dict[str, Feature]]:
    """Per scorer group feature dicts (all values scalar so they fit DimensionScore.features)."""
    n_sources = len({e.card_id for e in evidence})
    n_platforms = len({e.source for e in evidence})
    complaint_count = sum(1 for e in evidence if any(cue in e.quote.lower() for cue in COMPLAINT_CUES))
    growth, trend_status = trend_growth(idea_text, evidence, niches)
    competitor_count, competitor_names = competitors(evidence)
    match, required, missing = skill_match(idea_text, profile)
    lowered = idea_text.lower()
    risk_terms = [t for t in RISK_TERMS if _contains(lowered, t)]
    base: dict[str, Feature] = {"n_sources": n_sources, "n_platforms": n_platforms}
    hours_ratio = round(estimated_hours / max(1.0, profile.total_available_hours), 2)
    return {
        "demand_pain": {
            **base,
            "complaint_count": complaint_count,
            "trend_growth": growth,
            "trend_status": trend_status,
        },
        "competition_differentiation": {
            **base,
            "competitor_count": competitor_count,
            "competitor_names": ", ".join(competitor_names),
        },
        "feasibility": {
            "hours_ratio": hours_ratio,
            "estimated_hours": round(estimated_hours, 1),
            "available_hours": round(profile.total_available_hours, 1),
            "skill_match": match,
            "compute": profile.compute.value,
            "n_sources": n_sources,
        },
        "risk": {
            **base,
            "risk_flag_count": len(risk_terms),
            "risk_terms": ", ".join(risk_terms),
        },
        "learning": {
            "skill_gap_count": len(missing),
            "new_skills": ", ".join(missing),
            "required_skills": ", ".join(required),
            "goal": profile.goal.value,
            "n_sources": n_sources,
        },
    }
