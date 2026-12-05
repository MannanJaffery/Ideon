"""Bounded Ideator -> Gap Analyst -> Skeptic -> Critic debate (<= 3 rounds) and its resolution rules."""

from __future__ import annotations

from typing import Any

from ideon_schemas import ClaimCheckItem, ClaimCheckRequest, EvidenceItem, StudentProfile

from .contracts import Candidate
from .critic import verify_claims
from .generators import run_gap_analyst, run_ideator, run_skeptic
from .llm import AgentCall, UsageMeter

MAX_DEBATE_ROUNDS = 3


def resolve_round(
    candidates: list[Candidate],
    objections: list[dict[str, Any]],
    evidence: list[EvidenceItem],
    profile: StudentProfile,
    *,
    round_num: int,
    max_rounds: int = MAX_DEBATE_ROUNDS,
) -> dict[str, Any]:
    """Critic-check every Skeptic objection and decide each idea's fate for this round.

    * infeasible (estimated hours > available hours)        -> dropped (deterministic, profile based)
    * accepted fatal objection (Critic verified its evidence) -> dropped with the reason in the log
    * accepted major objection and rounds remain             -> sent back to the Ideator for revision
    * everything else                                        -> survives
    Objections the Critic rejects never affect an idea; they are logged as rejected.
    """
    claims = [
        ClaimCheckItem(
            claim_id=f"obj_{i}",
            text=o["objection"],
            evidence_ids=o.get("evidence_ids", []),
            dimension=o.get("dimension"),
        )
        for i, o in enumerate(objections)
    ]
    checked = verify_claims(ClaimCheckRequest(claims=claims), evidence).results if claims else []
    verified = {r.claim_id: r for r in checked}

    log: list[dict[str, Any]] = []
    survivors: list[str] = []
    dropped: list[dict[str, Any]] = []
    revise: list[dict[str, Any]] = []
    avail = profile.total_available_hours

    for cand in candidates:
        if cand.estimated_hours > avail:
            reason = (
                f"Estimated {cand.estimated_hours:.0f}h exceeds the {avail:.0f}h available to the student."
            )
            entry = {
                "round": round_num,
                "idea_id": cand.idea_id,
                "status": "dropped_infeasible",
                "reason": reason,
            }
            log.append(entry)
            dropped.append(entry)
            continue

        accepted: list[dict[str, Any]] = []
        for i, o in enumerate(objections):
            if o["idea_id"] != cand.idea_id:
                continue
            result = verified[f"obj_{i}"]
            if result.supported:
                accepted.append({**o, "verified_evidence_ids": result.verified_evidence_ids})
            else:
                log.append(
                    {
                        "round": round_num,
                        "idea_id": cand.idea_id,
                        "status": "objection_rejected_by_critic",
                        "reason": result.reason,
                        "objection": o["objection"],
                    }
                )

        fatal = [o for o in accepted if o["severity"] == "fatal"]
        major = [o for o in accepted if o["severity"] == "major"]
        if fatal:
            entry = {
                "round": round_num,
                "idea_id": cand.idea_id,
                "status": "dropped_by_skeptic",
                "reason": fatal[0]["objection"],
                "evidence_ids": fatal[0]["verified_evidence_ids"],
            }
            log.append(entry)
            dropped.append(entry)
        elif major and round_num < max_rounds:
            log.append(
                {
                    "round": round_num,
                    "idea_id": cand.idea_id,
                    "status": "revision_requested",
                    "reason": major[0]["objection"],
                    "evidence_ids": major[0]["verified_evidence_ids"],
                }
            )
            revise.append({"idea_id": cand.idea_id, "idea": cand.model_dump(), "objections": major})
            survivors.append(cand.idea_id)
        else:
            status = "survived_with_open_objection" if major else "survived_critic"
            entry = {"round": round_num, "idea_id": cand.idea_id, "status": status}
            if major:
                entry["reason"] = major[0]["objection"]
            log.append(entry)
            survivors.append(cand.idea_id)

    return {"survivors": survivors, "dropped": dropped, "revise": revise, "log": log}


async def run_debate(
    profile: StudentProfile,
    niche_wish: str,
    niches: list[dict[str, Any]],
    evidence: list[EvidenceItem],
    meter: UsageMeter,
    *,
    count: int = 3,
) -> dict[str, Any]:
    """In-process version of the full loop (used by POST /generate; the orchestrator drives the same
    steps itself so every agent call becomes its own live event)."""
    candidates: list[Candidate] = []
    pending_revisions: list[dict[str, Any]] = []
    debate_log: list[dict[str, Any]] = []
    rounds = 0

    for round_num in range(1, MAX_DEBATE_ROUNDS + 1):
        rounds = round_num
        ideas, call = await run_ideator(
            profile, niche_wish, niches, evidence, count=count, revise=pending_revisions or None
        )
        meter.add(call)
        by_id = {c.idea_id: c for c in candidates}
        for idea in ideas:
            by_id[idea.idea_id] = idea
        candidates = list(by_id.values())

        gaps, call = await run_gap_analyst(candidates, evidence)
        meter.add(call)
        objections, call = await run_skeptic(candidates, gaps, evidence, profile)
        meter.add(call)
        resolved = resolve_round(candidates, objections, evidence, profile, round_num=round_num)
        debate_log.extend(resolved["log"])
        candidates = [c for c in candidates if c.idea_id in set(resolved["survivors"])]
        pending_revisions = resolved["revise"]
        if not pending_revisions:
            break

    return {
        "ideas": [c.model_dump() for c in candidates],
        "debate_rounds": rounds,
        "debate_log": debate_log,
        "calls": [c.to_dict() for c in meter.calls],
        "usage": meter.usage(),
    }


def calls_payload(calls: list[AgentCall]) -> list[dict[str, Any]]:
    return [c.to_dict() for c in calls]
