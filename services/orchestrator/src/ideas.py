"""Post-verdict actions on a stored idea: Challenge (critic re-check) and What-if (new version)."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException
from ideon_schemas import EvidenceItem
from pydantic import BaseModel, Field

from . import clients
from .config import settings
from .models import Call
from .pipeline import agent_calls, evidence_counts, evidence_fingerprint, usage_fields
from .retry import RetryableStatus, ServiceError
from .runtime import get_engine
from .state import RunState

router = APIRouter(tags=["ideas"])

DIMENSION_PATTERN = "^(demand_pain|competition|differentiation|feasibility|risk|learning)$"


class ChallengePayload(BaseModel):
    user_id: str = Field(..., min_length=1)
    claim_text: str = Field(..., min_length=5, max_length=1000)
    dimension: str = Field(..., pattern=DIMENSION_PATTERN)


class WhatIfPayload(BaseModel):
    user_id: str = Field(..., min_length=1)
    change: str = Field(..., min_length=3, max_length=500)
    dimension: str = Field(..., pattern=DIMENSION_PATTERN)
    delta: float = Field(..., ge=-5.0, le=5.0)


def load_snapshot(user_id: str, idea_id: str) -> dict[str, Any]:
    snap = get_engine().store.load_snapshot(user_id, idea_id)
    if snap is None:
        raise HTTPException(status_code=404, detail="Idea snapshot not found")
    return snap


async def call_service(
    method: str,
    url: str,
    body: Any = None,
    timeout: float = 20.0,
    headers: dict[str, str] | None = None,
) -> Any:
    """One-shot call (users are waiting): transient failures surface as 502."""
    try:
        data, _ = await clients.request_json(method, url, json=body, timeout=timeout, headers=headers)
    except (RetryableStatus, ServiceError) as exc:
        raise HTTPException(status_code=502, detail=f"Downstream service error: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Downstream service unavailable: {exc}") from exc
    return data


def verdict_payload(
    snap: dict[str, Any], idea_id: str, scores: list[dict[str, Any]], **extra: Any
) -> dict[str, Any]:
    prev = snap["verdict"]
    return {
        "idea_id": idea_id,
        "run_id": prev["run_id"],
        "version": prev["version"] + 1,
        "profile": snap["profile"],
        "scores": scores,
        "n_sources": snap["n_sources"],
        "n_platforms": snap["n_platforms"],
        "estimated_hours": extra.pop("estimated_hours", snap["estimated_hours"]),
        "risk_blocker": snap.get("risk_blocker"),
        "duplicate_product": snap.get("duplicate_product"),
        **extra,
    }


async def save_new_version(
    user_id: str, idea_id: str, snap: dict[str, Any], verdict: dict[str, Any], change: str
) -> dict[str, Any]:
    """Persist verdict N+1 through the gateway history and update the snapshot atomically."""
    eng = get_engine()
    result = {
        **verdict,
        "title": snap["title"],
        "idea_text": snap["idea_text"],
        "evidence": snap["evidence"],
        "estimated_hours": snap["estimated_hours"],
        "risk_blocker": snap.get("risk_blocker"),
        "duplicate_product": snap.get("duplicate_product"),
    }
    stored = await call_service(
        "POST",
        f"{settings.gateway_url}/internal/persist",
        {
            "user_id": user_id,
            "title": snap["title"],
            "idea_text": snap["idea_text"],
            "source": snap.get("source", "own"),
            "result": result,
            "change": change,
            "cache": False,
        },
        timeout=10.0,
        headers={"X-Internal-Token": settings.internal_token},
    )
    verdict = {**verdict, "version": stored["version"]}
    snap["verdict"] = verdict
    eng.store.save_snapshot(user_id, idea_id, snap)
    return verdict


IDEA_TEXT_ID = "idea_text#c0"
NO_SHARED_TERMS = "none shared with the idea"
_EVIDENCE_MARK = re.compile(r"(?i)evidence:\s*")


def claim_core(claim: str) -> str:
    """A scorer reason is 'metrics. Evidence: "quote" (key terms: ...)': the checkable claim is the evidence
    part, metric boilerplate (counts, ratios) can never appear in a quote."""
    parts = _EVIDENCE_MARK.split(claim, maxsplit=1)
    if len(parts) != 2 or not parts[1].strip():
        return claim
    return re.sub(r"\(key terms:\s*", "(", parts[1]).strip().strip('"')


@router.post("/ideas/{idea_id}/challenge")
async def challenge_idea(idea_id: str, payload: ChallengePayload) -> dict[str, Any]:
    """Critic re-checks a claim against the evidence its dimension cites: defended or removed.

    A removed claim counts as an accepted objection on that dimension (M11: -0.5 score, -0.1 confidence,
    capped at -1.0 per dimension in total) and creates a new, persisted version.
    """
    snap = load_snapshot(payload.user_id, idea_id)
    verdict = snap["verdict"]
    score = next((s for s in snap["scores"] if s["dimension"] == payload.dimension), None)
    if score is None:
        raise HTTPException(status_code=422, detail=f"No {payload.dimension} score on this idea")

    # The claim is re-checked against the evidence cited for its dimension plus the idea text itself.
    idea_pool = {
        "evidence_id": IDEA_TEXT_ID,
        "card_id": "idea_text",
        "quote": str(snap.get("idea_text", ""))[:1500] or "idea",
        "source": "idea",
        "url": "idea://text",
    }
    off_topic = NO_SHARED_TERMS in payload.claim_text
    checked = await call_service(
        "POST",
        f"{settings.agents_url}/check",
        {
            "claims": [
                {
                    "claim_id": "challenge_1",
                    "text": claim_core(payload.claim_text),
                    "evidence_ids": [*score.get("evidence_ids", []), IDEA_TEXT_ID],
                    "dimension": payload.dimension,
                }
            ],
            "evidence": [*snap["evidence"], idea_pool],
        },
    )
    result = checked["results"][0]
    reason = str(result["reason"])
    if "injection guardrail" in reason:
        raise HTTPException(status_code=400, detail=reason)

    real_ids = [i for i in result["verified_evidence_ids"] if i != IDEA_TEXT_ID]
    if off_topic:  # the cited evidence shares no key term with the idea: it cannot back the score
        result = {**result, "supported": False}
        reason = "The evidence cited for this score shares no key terms with the idea."
    supported = bool(result["supported"]) and bool(real_ids)  # the idea text alone never proves a claim
    if bool(result["supported"]) and not real_ids:
        reason = "Only the idea text matches the claim; none of the cited evidence supports it."
    if supported:
        return {
            "outcome": "defended",
            "supported": True,
            "reason": reason,
            "verified_evidence_ids": real_ids,
            "verdict": verdict,
        }

    objections = [*snap.get("objections", []), payload.dimension]
    new_verdict = await call_service(
        "POST",
        f"{settings.verdict_url}/verdict",
        verdict_payload(snap, idea_id, snap["scores"], accepted_objections=objections),
        timeout=15.0,
    )
    snap["objections"] = objections
    await get_engine().stamp_versions(new_verdict)
    new_verdict = await save_new_version(
        payload.user_id, idea_id, snap, new_verdict, f"Challenge removed claim on {payload.dimension}"
    )
    return {
        "outcome": "removed",
        "supported": False,
        "reason": reason,
        "verified_evidence_ids": [],
        "verdict": new_verdict,
    }


EVIDENCE_DRIVEN = frozenset({"demand_pain", "competition", "differentiation"})


async def refresh_evidence(evidence: list[dict[str, Any]], new_text: str) -> list[dict[str, Any]]:
    """Retrieve evidence for the changed idea and merge it in (a concrete change can surface new cards)."""
    try:
        data, _ms = await clients.request_json(
            "POST", f"{settings.kb_url}/search", json={"query": new_text[-1200:], "top_k": 8}, timeout=20.0
        )
    except Exception:  # noqa: BLE001 - enrichment only; the existing evidence still scores
        return evidence
    known = {e["evidence_id"] for e in evidence}
    fresh = [
        EvidenceItem.model_validate(i).model_dump(mode="json")
        for i in data
        if isinstance(i, dict) and i.get("evidence_id") not in known
    ]
    return [*evidence, *fresh][:16]


CHANGE_SEP = chr(10) * 2 + "Change applied: "
GROUP_OF = {
    "competition": ("competition", "differentiation"),
    "differentiation": ("competition", "differentiation"),
}


@router.post("/ideas/{idea_id}/whatif")
async def apply_whatif(idea_id: str, payload: WhatIfPayload) -> dict[str, Any]:
    """Apply a change to the idea: re-run the affected scorer(s) with the change, then M11 -> version N+1.

    The change text is appended to the idea (it becomes part of version N+1's text); only the scorer group
    of ``dimension`` is re-scored (feasibility also re-estimates build hours). ``delta`` is the improvement
    the student hopes for: the new score is whatever the scorer says, and both are reported.
    """
    eng = get_engine()
    snap = load_snapshot(payload.user_id, idea_id)
    rail = await call_service(
        "POST",
        f"{settings.agents_url}/rail",
        {"texts": {"change": payload.change}, "lists": {}},
        timeout=10.0,
    )
    if rail["blocked"]:
        raise HTTPException(status_code=400, detail="Change blocked by the injection guardrail")
    change = rail["texts"]["change"]

    new_text = snap["idea_text"] + CHANGE_SEP + change
    dims = list(GROUP_OF.get(payload.dimension, (payload.dimension,)))
    profile = snap["profile"]
    transient = RunState(
        run_id=f"{snap['run_id']}:whatif:{snap['verdict']['version'] + 1}",
        workflow="validate",
        user_id=payload.user_id,
    )

    hours = float(snap["estimated_hours"])
    estimate = snap.get("estimate")
    if payload.dimension == "feasibility":
        est_data = await call_service(
            "POST",
            f"{settings.agents_url}/estimate",
            {"idea_text": new_text, "profile": profile},
            timeout=40.0,
        )
        estimate = est_data["estimate"]
        hours = float(estimate["estimated_hours"])
        for call in agent_calls(est_data, "/estimate", 0):
            eng.record_call(transient, "estimate", call)

    evidence = snap["evidence"]
    if payload.dimension in EVIDENCE_DRIVEN:
        evidence = await refresh_evidence(evidence, new_text)

    scoring_inputs = {
        "context": new_text,
        "profile": profile,
        "evidence": evidence_fingerprint(evidence),
        "hours": hours,
        "dimensions": dims,
    }
    cache_key = eng.step_key("whatif_scorers", scoring_inputs)
    cached = eng.store.cache_get(cache_key)
    if cached is not None:
        rescored = cached["output"]
    else:
        scored = await call_service(
            "POST",
            f"{settings.agents_url}/score-all",
            {
                "idea_text": new_text,
                "profile": profile,
                "evidence": evidence,
                "estimated_hours": hours,
                "dimensions": dims,
            },
            timeout=60.0,
        )
        rescored = scored["scores"]
        eng.record_call(
            transient,
            "scorers",
            Call(
                "llm_call",
                "validation_scorers",
                f"What-if re-scored {', '.join(dims)}",
                tool="agents.score_all",
                latency_ms=0,
                **usage_fields(scored.get("usage", {})),
            ),
        )
        if not any(s.get("abstained") for s in rescored):
            eng.store.cache_set(cache_key, {"output": rescored}, ttl=6 * 3600)

    by_dim = {s["dimension"]: s for s in rescored}
    before = {s["dimension"]: s["score"] for s in snap["scores"]}
    scores = [by_dim.get(s["dimension"], s) for s in snap["scores"]]
    new_verdict = await call_service(
        "POST",
        f"{settings.verdict_url}/verdict",
        verdict_payload(
            snap,
            idea_id,
            scores,
            accepted_objections=snap.get("objections", []),
            estimated_hours=hours,
        ),
        timeout=15.0,
    )
    await eng.stamp_versions(new_verdict)
    n_sources, n_platforms = evidence_counts(evidence, new_text)
    snap.update(
        {
            "scores": scores,
            "idea_text": new_text,
            "estimated_hours": hours,
            "estimate": estimate,
            "evidence": evidence,
            "n_sources": max(n_sources, snap.get("n_sources", 0)),
            "n_platforms": max(n_platforms, snap.get("n_platforms", 0)),
        }
    )
    new_verdict = await save_new_version(payload.user_id, idea_id, snap, new_verdict, f"What-if: {change}")
    await eng.drain()
    after = by_dim.get(payload.dimension, {}).get("score", before.get(payload.dimension, 0.0))
    achieved = round(float(after) - float(before.get(payload.dimension, 0.0)), 2)
    note = None
    if achieved == 0 and payload.dimension in EVIDENCE_DRIVEN:
        note = (
            "The score did not move: this dimension is driven by evidence, and the change text added none. "
            "Describe a concrete change (a narrower audience, a distinct feature) to retrieve new evidence."
        )
    elif achieved == 0:
        note = (
            f"The {payload.dimension} score did not move: the scorer re-read the idea with your change and "
            "found no basis to raise it. The proposal is a target, not a guarantee; make the change concrete "
            "in the idea text and re-validate to measure it."
        )
    return {
        "note": note,
        "verdict": new_verdict,
        "rescored": [
            {
                "dimension": d,
                "before": before.get(d),
                "after": by_dim[d]["score"],
                "abstained": by_dim[d]["abstained"],
            }
            for d in dims
            if d in by_dim
        ],
        "requested_delta": payload.delta,
        "achieved_delta": round(float(after) - float(before.get(payload.dimension, 0.0)), 2),
    }
