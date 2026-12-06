"""heuristic-baseline@v1: transparent, content-aware rubric scorer (NOT a trained model).

It reads the evidence text, computes explicit features (keyword overlap with the idea, complaint / gap /
competitor / risk cue counts, source and platform diversity, trend growth, hours ratio) and maps them onto the
rubric anchors per dimension. It exists so the pipeline works with no GPU and is the honest comparison point
for the fine-tuned model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

MODEL_NAME = "heuristic-baseline@v1"

_TOKEN = re.compile(r"[a-z][a-z0-9+#.-]{2,}")
_STOP = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "but", "not", "you", "your", "have",
    "has", "had", "can", "will", "all", "any", "one", "its", "into", "than", "then", "them", "they", "their",
    "who", "how", "what", "when", "where", "why", "which", "about", "over", "more", "most", "very", "just",
    "like", "also", "use", "using", "used", "make", "made", "new", "tool", "app", "build", "built", "idea",
}  # fmt: skip
COMPLAINT = re.compile(
    r"\b(annoying|frustrat\w*|painful|hate|wish|struggl\w*|tedious|too slow|slow|broken|can'?t|cannot|"
    r"missing|lack\w*|no way to|need(s)? a|looking for|there'?s no|terrible|nightmare|headache|hard to|"
    r"difficult|waste|manual\w*|expensive|unreliable|buggy|doesn'?t work)\b",
    re.IGNORECASE,
)
GAP_CUES = re.compile(
    r"\b(no good|missing|lack\w*|wish|can'?t|cannot|doesn'?t (support|have)|unlike|alternative to|"
    r"no (tool|way|option)|nothing (exists|works)|underserved|poor ux|clunky|outdated)\b",
    re.IGNORECASE,
)
COMPETITOR_CUES = re.compile(
    r"\b(competitor\w*|alternative to|already exists?|similar to|like (notion|slack|jira|github|trello)|"
    r"market leader|incumbent\w*|raised \$|funded|series [a-c]|launched|yc [a-z]\d{2}|ycombinator)\b",
    re.IGNORECASE,
)
RISK_CUES = {
    "scraping": re.compile(r"\bscrap(e|ing|er)\w*|crawl\w*\b", re.IGNORECASE),
    "pii": re.compile(r"\b(pii|personal data|gdpr|privacy|biometric|location data|private data)\b", re.I),
    "regulated": re.compile(
        r"\b(medical|health(care)?|patient|hipaa|financial advice|lending|crypto|gambl\w*)\b", re.I
    ),
    "copyright": re.compile(r"\b(copyright|licen[sc]e|piracy|dmca|trademark)\b", re.IGNORECASE),
    "minors": re.compile(r"\b(children|kids|minors|coppa)\b", re.IGNORECASE),
    "tos": re.compile(r"\b(terms of service|tos violation|rate limit|api shutdown|deprecated api)\b", re.I),
}
RISK_MITIGATION = re.compile(
    r"\b(official api|open[- ]source|opt-in|anonymi[sz]ed|robots\.txt|public api)\b", re.I
)
HARD_CUES = re.compile(
    r"\b(gpu|hardware|robot\w*|real-time|realtime|distributed|blockchain|custom (model|chip)|ar/vr|drone|"
    r"self-driving|regulatory approval|large-scale|petabyte)\b",
    re.IGNORECASE,
)
TECH_CUES = re.compile(
    r"\b(kubernetes|docker|rag|llm|fine-?tun\w*|lora|embedding\w*|vector|rust|go(lang)?|distributed|"
    r"graphql|terraform|ci/cd|observability|react|fastapi|postgres|redis|mlops|agent\w*|webassembly|"
    r"compiler|kafka|spark|pytorch|transformers?)\b",
    re.IGNORECASE,
)


def keywords(text: str) -> set[str]:
    return {t for t in _TOKEN.findall(text.lower()) if t not in _STOP}


@dataclass
class EvidenceView:
    evidence_id: str
    card_id: str
    source: str
    quote: str
    relevance: float  # share of idea keywords present in the quote
    complaints: int
    gaps: int
    competitors: int
    risks: int


def _num(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def analyse_evidence(idea_text: str, evidence: list[dict[str, Any]]) -> list[EvidenceView]:
    idea_kw = keywords(idea_text)
    out: list[EvidenceView] = []
    for e in evidence:
        quote = str(e.get("quote", ""))
        kw = keywords(quote)
        relevance = len(idea_kw & kw) / len(idea_kw) if idea_kw else 0.0
        out.append(
            EvidenceView(
                evidence_id=str(e["evidence_id"]),
                card_id=str(e.get("card_id", "")),
                source=str(e.get("source", "")),
                quote=quote,
                relevance=round(relevance, 3),
                complaints=len(COMPLAINT.findall(quote)),
                gaps=len(GAP_CUES.findall(quote)),
                competitors=len(COMPETITOR_CUES.findall(quote)),
                risks=sum(1 for rx in RISK_CUES.values() if rx.search(quote)),
            )
        )
    return out


def _round_half(x: float) -> float:
    return round(min(5.0, max(0.0, x)) * 2) / 2


def _top(views: list[EvidenceView], key: str, n: int = 3) -> list[str]:
    ranked = sorted(views, key=lambda v: (-getattr(v, key), -v.relevance, v.evidence_id))
    picked = [v.evidence_id for v in ranked if getattr(v, key) > 0][:n]
    if len(picked) < n:
        rest = sorted(views, key=lambda v: (-v.relevance, v.evidence_id))
        for v in rest:
            if v.evidence_id not in picked:
                picked.append(v.evidence_id)
            if len(picked) >= n:
                break
    return picked[:n]


def score_dimension(
    dimension: str, idea_text: str, evidence: list[dict[str, Any]], features: dict[str, Any]
) -> dict[str, Any]:
    """Return {score, confidence, evidence_ids, reason, features} for one rubric dimension."""
    views = analyse_evidence(idea_text, evidence)
    n_ev = len(views)
    n_sources = int(_num(features.get("n_sources"), len({v.card_id for v in views})))
    n_platforms = int(_num(features.get("n_platforms"), len({v.source for v in views})))
    relevant = [v for v in views if v.relevance >= 0.15]
    mean_rel = sum(v.relevance for v in views) / n_ev if n_ev else 0.0
    complaint_count = sum(1 for v in views if v.complaints)
    trend_growth = _num(features.get("trend_growth"), 0.0)
    hours_ratio = _num(features.get("hours_ratio"), -1.0)
    idea_blob = idea_text + " " + " ".join(v.quote for v in views)

    computed: dict[str, float | int | str | bool] = {
        "n_evidence": n_ev,
        "n_sources": n_sources,
        "n_platforms": n_platforms,
        "relevant_evidence": len(relevant),
        "mean_keyword_overlap": round(mean_rel, 3),
        "complaint_count": complaint_count,
    }
    score = 2.5
    cite_key = "relevance"
    why = ""

    if dimension == "demand_pain":
        rel_cards = {v.card_id for v in relevant}
        rel_platforms = len({v.source for v in relevant})
        eff_sources = min(n_sources, len(rel_cards))
        n_platforms = min(n_platforms, max(1, rel_platforms))
        if eff_sources == 0:
            score = 0.5  # evidence exists but none of it is about this idea
        elif eff_sources >= 5 and n_platforms >= 2 and trend_growth > 0:
            score = 5.0
        elif eff_sources >= 4 and n_platforms >= 2:
            score = 4.0
        elif eff_sources >= 2:
            score = 3.0 if mean_rel >= 0.1 else 2.5
        elif eff_sources == 1:
            score = 1.5 if mean_rel >= 0.1 else 1.0
        score += 0.5 if complaint_count >= 2 else 0.0
        score -= 1.0 if (mean_rel < 0.05 and eff_sources > 0) else 0.0
        computed["trend_growth"] = trend_growth
        cite_key = "complaints"
        why = f"{eff_sources} effective sources on {n_platforms} platforms, {complaint_count} complaints"
    elif dimension == "competition":
        competitors = [
            v
            for v in relevant
            if v.relevance >= 0.2
            and (
                v.competitors
                or v.source in {"yc", "producthunt", "github"}
                or v.quote.lstrip().lower().startswith("show hn")
            )
        ]
        funded = sum(
            1 for v in views if re.search(r"raised \$|funded|series [a-c]|yc [a-z]\d{2}", v.quote, re.I)
        )
        n_comp = len(competitors)
        score = (
            5.0
            if n_comp == 0
            else 4.0
            if n_comp <= 2
            else 3.0
            if n_comp <= 5
            else 2.0
            if n_comp <= 8
            else 1.0
        )
        score -= 0.5 if funded >= 2 else 0.0
        if not relevant:
            score = 2.5  # nothing on topic retrieved: no competitors seen is ignorance, not an open market
        computed.update({"competitor_count": n_comp, "funded_competitors": funded})
        cite_key = "competitors"
        why = f"{n_comp} relevant competing products ({funded} funded) in evidence"
    elif dimension == "differentiation":
        gap_mentions = sum(v.gaps for v in views)
        overlap = sum(
            1 for v in relevant if v.source in {"yc", "producthunt", "github"} and v.relevance >= 0.4
        ) / max(1, len(relevant))
        score = 2.0 + min(2.0, 0.5 * gap_mentions) - (1.0 if overlap > 0.6 else 0.0)
        computed.update({"gap_mentions": gap_mentions, "feature_overlap_ratio": round(overlap, 2)})
        cite_key = "gaps"
        why = f"{gap_mentions} explicit gap/complaint-vs-incumbent mentions, overlap ratio {overlap:.2f}"
    elif dimension == "feasibility":
        hard = len(HARD_CUES.findall(idea_text))
        if hours_ratio < 0:
            score = 3.0
        elif hours_ratio <= 0.5:
            score = 4.5
        elif hours_ratio <= 0.75:
            score = 4.0
        elif hours_ratio <= 1.0:
            score = 3.0
        elif hours_ratio <= 1.25:
            score = 2.0
        elif hours_ratio <= 2.0:
            score = 1.5
        else:
            score = 1.0
        score -= min(1.0, 0.5 * hard)
        computed.update({"hours_ratio": hours_ratio, "hard_requirement_cues": hard})
        ratio_txt = hours_ratio if hours_ratio >= 0 else "unknown"
        why = f"hours_ratio={ratio_txt}, {hard} hard-requirement cues in idea"
    elif dimension == "risk":
        found = {name for name, rx in RISK_CUES.items() if rx.search(idea_blob)}
        mitigated = bool(RISK_MITIGATION.search(idea_blob))
        dependency = max(1, n_platforms)
        score = 5.0 - 0.75 * len(found) - (0.5 if dependency >= 3 else 0.0) + (0.5 if mitigated else 0.0)
        computed.update(
            {"risk_cues": ",".join(sorted(found)) or "none", "platform_dependency_count": dependency,
             "mitigation_mentioned": mitigated}
        )  # fmt: skip
        cite_key = "risks"
        why = f"risk cues: {', '.join(sorted(found)) or 'none'}; {dependency} platform dependencies"
    elif dimension == "learning":
        techs = {m.group(0).lower() for m in TECH_CUES.finditer(idea_text)}
        score = 2.0 + 0.5 * min(5, len(techs))
        goal_alignment = _num(features.get("goal_alignment"), -1.0)
        if goal_alignment >= 0:
            score = 0.5 * score + 0.5 * (goal_alignment * 5)
            computed["goal_alignment"] = goal_alignment
        computed["new_skills_count"] = len(techs)
        why = f"{len(techs)} modern-engineering skill cues in the idea"
    else:
        raise ValueError(f"unknown dimension {dimension}")

    score = _round_half(score)
    evidence_ids = _top(views, cite_key)
    confidence = 0.30 + 0.08 * min(5, n_ev) + 0.25 * min(1.0, mean_rel * 2)
    if dimension == "feasibility" and hours_ratio < 0:
        confidence -= 0.15
    confidence = round(min(0.75, max(0.2, confidence)), 2)
    reason = f"Heuristic baseline: {why}; keyword overlap {mean_rel:.2f}."
    top = next((v for i in evidence_ids for v in views if v.evidence_id == i), None)
    if top is not None:  # quote the key evidence terms so the claim can be re-checked against its evidence
        terms = sorted(keywords(idea_text) & keywords(top.quote))
        snippet = " ".join(top.quote.split())[:110]
        shown = ", ".join(terms[:5]) or "none shared with the idea"
        reason += f' Evidence: "{snippet}" (key terms: {shown})'
    return {
        "score": score,
        "confidence": confidence,
        "evidence_ids": evidence_ids,
        "reason": reason,
        "features": computed,
    }
