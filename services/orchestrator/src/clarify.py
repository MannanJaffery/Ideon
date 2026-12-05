"""Clarifying questions: ask ONLY when an unknown would change the verdict.

Two unknowns are modelled, each with an explicit "would it change the verdict?" test:

* scope   - the build-hours range straddles the student's available hours, so the feasibility gate
            (estimated_hours > available_hours -> NO-GO) depends on which scope the student means.
* target_user - the idea names no audience *and* the first-pass verdict is BORDERLINE (it flips under the
            engine's own sensitivity perturbations) with all hard gates passing, so the demand/competition
            context the answer provides could tip it.

A stable verdict, or one decided by a hard gate, is never interrupted with a question.
"""

from __future__ import annotations

import re
from typing import Any

AUDIENCE_TERMS = (
    "student",
    "developer",
    "engineer",
    "team",
    "freelancer",
    "teacher",
    "educator",
    "researcher",
    "designer",
    "manager",
    "founder",
    "startup",
    "marketer",
    "analyst",
    "creator",
    "parent",
    "patient",
    "doctor",
    "nurse",
    "gamer",
    "seller",
    "shopper",
    "customer",
    "user",
    "business",
    "compan",
    "school",
    "clinic",
    "farmer",
    "writer",
    "musician",
    "artist",
    "consumer",
    "professional",
    "recruiter",
    "investor",
    "maintainer",
    "devops",
    "sre",
    "agency",
    "nonprofit",
    "researcher",
)
_AUDIENCE_RX = re.compile(r"\b(?:" + "|".join(AUDIENCE_TERMS) + r")", re.IGNORECASE)
_SCOPE_SMALL_RX = re.compile(r"\b(core|mvp|minimal|minimum|smaller|small|one main|single)\b", re.IGNORECASE)

TARGET_USER = "target_user"
SCOPE = "scope"
LABELS = {TARGET_USER: "Target user", SCOPE: "Intended scope"}


def has_audience(text: str) -> bool:
    return bool(_AUDIENCE_RX.search(text))


def scope_factor(answers: list[dict[str, str]]) -> float:
    """Hours multiplier implied by a scope answer (1.0 when unanswered or 'full scope')."""
    for answer in answers:
        if answer.get("question_id") == SCOPE and _SCOPE_SMALL_RX.search(answer.get("answer", "")):
            return 0.6
    return 1.0


def answered_ids(answers: list[dict[str, str]]) -> set[str]:
    return {a.get("question_id", "") for a in answers}


def idea_context(text: str, answers: list[dict[str, str]]) -> str:
    """Idea text with the student's clarifications merged in (what scorers/estimator see)."""
    if not answers:
        return text
    lines = [f"- {LABELS.get(a.get('question_id', ''), 'Note')}: {a['answer']}" for a in answers]
    return text + "\n\nClarifications from the student:\n" + "\n".join(lines)


def scope_question(estimate: dict[str, Any], available_hours: float) -> dict[str, Any] | None:
    low, high = float(estimate["low"]), float(estimate["high"])
    if not (low <= available_hours < high):
        return None  # feasibility gate has the same outcome for the whole range: nothing to ask
    return {
        "question_id": SCOPE,
        "question": "Roughly how big should the first version be?",
        "why": (
            f"The build estimate ranges {low:.0f}-{high:.0f}h but you have {available_hours:.0f}h available, "
            "so the scope decides whether the feasibility gate passes."
        ),
        "options": ["Core MVP only (one main feature)", "Full feature set as described"],
    }


def target_user_question(idea_text: str, verdict: dict[str, Any]) -> dict[str, Any] | None:
    if has_audience(idea_text):
        return None
    gates = verdict.get("gates", {})
    if any(str(gates.get(g)) == "fail" for g in ("evidence", "feasibility", "risk", "duplicate")):
        return None  # a hard gate decides the verdict; the audience cannot change it
    if verdict.get("stability") != "BORDERLINE":
        return None  # verdict survives every sensitivity perturbation; the answer cannot flip it
    flips = verdict.get("sensitivity", {}).get("flipped", 0)
    return {
        "question_id": TARGET_USER,
        "question": "Who is the primary user of this idea?",
        "why": (
            "The idea does not say who it is for. Demand and competition depend on the audience, and the "
            f"current verdict is borderline ({flips} sensitivity perturbations flip it)."
        ),
        "options": ["Students", "Developers", "Small teams or startups", "General consumers"],
    }
