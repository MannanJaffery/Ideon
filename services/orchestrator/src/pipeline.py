"""Validate and Discover workflows built from engine steps (each step is resumable and persisted)."""

from __future__ import annotations

import hashlib
import os
import re
from typing import Any

from ideon_schemas import EvidenceItem, StudentProfile

from . import clarify, clients
from .engine import Engine
from .estimation import heuristic_estimate
from .models import Call, InputBlocked, StepResult, WaitClarification
from .state import RunState, RunStatus


def _model_of(scores: list[dict[str, Any]]) -> str | None:
    models = sorted({str(s.get("model")) for s in scores if s.get("model")})
    return ", ".join(models) if models else None


def usage_fields(usage: dict[str, Any]) -> dict[str, Any]:
    """Token counts reported by a service (``tokens_in``/``tokens_out`` and optional per-model split)."""
    models = {
        str(m): {"tokens_in": int(u.get("tokens_in", 0)), "tokens_out": int(u.get("tokens_out", 0))}
        for m, u in (usage.get("models") or {}).items()
    }
    tokens_in = sum(u["tokens_in"] for u in models.values()) if models else int(usage.get("tokens_in", 0))
    tokens_out = sum(u["tokens_out"] for u in models.values()) if models else int(usage.get("tokens_out", 0))
    return {"tokens_in": tokens_in, "tokens_out": tokens_out, "usage_models": models}


def evidence_fingerprint(evidence: list[dict[str, Any]]) -> list[list[str]]:
    """(id, hash of quote) pairs: cache keys must change when the content behind an id changes."""
    return [[e["evidence_id"], hashlib.sha256(e["quote"].encode("utf-8")).hexdigest()[:16]] for e in evidence]


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# --------------------------------------------------------------------------------------------------
# Step implementations
# --------------------------------------------------------------------------------------------------
async def rail_check(
    eng: Engine,
    texts: dict[str, str],
    lists: dict[str, list[str]],
    *,
    agent: str = "input_rail",
) -> StepResult:
    """M12 input rail: block injected user text, sanitise profile lists. Counted as blocked_injections."""
    data, ms = await clients.request_json(
        "POST", f"{eng.cfg.agents_url}/rail", json={"texts": texts, "lists": lists}, timeout=10.0
    )
    blocked: dict[str, str] = data.get("blocked", {})
    count = int(data.get("blocked_injections", 0))
    if blocked:
        message = f"Input rail blocked {', '.join(blocked)} (prompt-injection pattern)"
    elif count:
        message = f"Input rail removed {count} injection-like profile item(s)"
    else:
        message = "Input rail passed"
    return StepResult(
        {"texts": data["texts"], "lists": data["lists"], "blocked": blocked, "blocked_injections": count},
        [
            Call(
                "decision",
                agent,
                message,
                tool="agents.rail",
                latency_ms=ms,
                error="blocked_injection" if blocked else None,
                payload={"blocked_injections": count},
            )
        ],
    )


_VERDICT_ORDER = {"GO": 0, "PIVOT": 1, "INSUFFICIENT_EVIDENCE": 2, "NO-GO": 3}
_TERM = re.compile(r"[a-z0-9][a-z0-9+#]{3,}")


def relevant_evidence(
    evidence: list[dict[str, Any]], idea_text: str, min_shared: int | None = None
) -> list[dict[str, Any]]:
    """Evidence items about the idea (>= EVIDENCE_MIN_SHARED shared key terms, default 3).

    KB search always returns its nearest cards, so for a thin idea the evidence gate must count only the
    cards that are actually on topic. EVIDENCE_MIN_SHARED=0 disables the filter.
    """
    if min_shared is None:
        min_shared = int(os.getenv("EVIDENCE_MIN_SHARED", "3"))
    idea_terms = {t.rstrip("s") for t in _TERM.findall(idea_text.lower())}
    return [
        e
        for e in evidence
        if len(idea_terms & {t.rstrip("s") for t in _TERM.findall(str(e.get("quote", "")).lower())})
        >= min_shared
    ]


def evidence_counts(evidence: list[dict[str, Any]], idea_text: str) -> tuple[int, int]:
    rel = relevant_evidence(evidence, idea_text)
    return len({e["card_id"] for e in rel}), len({e["source"] for e in rel})


async def evidence_step(eng: Engine, query: str) -> StepResult:
    data, ms = await clients.request_json(
        "POST", f"{eng.cfg.kb_url}/search", json={"query": query, "top_k": 8}, timeout=20.0
    )
    evidence = [EvidenceItem.model_validate(item).model_dump(mode="json") for item in data]
    n_sources, n_platforms = evidence_counts(evidence, query)
    calls = [
        Call(
            "tool_call",
            "kb_retriever",
            f"Retrieved {len(evidence)} evidence items ({n_sources} on-topic sources, "
            f"{n_platforms} platforms)",
            tool="kb.search",
            latency_ms=ms,
        )
    ]
    niches: list[dict[str, Any]] = []
    try:  # trend context for the scorers; its absence only means trend_growth is unknown
        raw, ms2 = await clients.request_json("GET", f"{eng.cfg.kb_url}/niches", timeout=10.0)
        niches = [
            {k: n.get(k) for k in ("name", "size", "trend_slope", "trend_status")}
            for n in raw
            if isinstance(n, dict)
        ][:20]
        calls.append(
            Call(
                "tool_call",
                "niche_analyst",
                f"Loaded {len(niches)} niche trends",
                tool="kb.niches",
                latency_ms=ms2,
            )
        )
    except Exception as exc:  # noqa: BLE001 - non-critical enrichment
        calls.append(
            Call(
                "tool_call",
                "niche_analyst",
                f"Niche trends unavailable ({type(exc).__name__}); trend_growth will be unknown",
                tool="kb.niches",
                error=None,
            )
        )
    return StepResult(
        {"evidence": evidence, "n_sources": n_sources, "n_platforms": n_platforms, "niches": niches}, calls
    )


def agent_calls(data: dict[str, Any], path: str, latency_ms: int) -> list[Call]:
    """Turn the ``calls`` an agent endpoint reports (tokens, latency, offline/fallback) into events."""
    calls: list[Call] = []
    for c in data.get("calls", []):
        offline = bool(c.get("offline"))
        calls.append(
            Call(
                "decision" if offline else "llm_call",
                str(c["agent"]),
                str(c.get("message") or c["agent"]),
                tool=f"agents{path}",
                model=str(c.get("model")),
                tokens_in=int(c.get("tokens_in", 0)),
                tokens_out=int(c.get("tokens_out", 0)),
                latency_ms=int(c.get("latency_ms") or latency_ms),
                fallback=bool(c.get("fallback")),
                payload={"fallback_reason": c["error"]} if c.get("fallback") and c.get("error") else None,
            )
        )
    return calls


async def estimate_step(
    eng: Engine, idea_text: str, profile: dict[str, Any], scope_factor: float = 1.0
) -> StepResult:
    """Build-hours estimate from the Estimator agent (LLM + rubric + sanity bounds, or marked heuristic)."""
    data, ms = await clients.request_json(
        "POST",
        f"{eng.cfg.agents_url}/estimate",
        json={"idea_text": idea_text, "profile": profile, "scope_factor": scope_factor},
        timeout=40.0,
    )
    est = data["estimate"]
    calls = agent_calls(data, "/estimate", ms)
    for call in calls:
        call.payload = {
            **(call.payload or {}),
            "method": est["method"],
            "components": est.get("components", []),
        }
    return StepResult({"estimate": est}, calls)


async def risk_step(eng: Engine, idea_text: str, evidence: list[dict[str, Any]]) -> StepResult:
    """Risk blocker and duplicate product from KB evidence; these feed the M11 hard gates."""
    data, ms = await clients.request_json(
        "POST",
        f"{eng.cfg.agents_url}/risk",
        json={"idea_text": idea_text, "evidence": evidence},
        timeout=15.0,
    )
    found = [x for x in (data.get("risk_blocker"), data.get("duplicate_product")) if x]
    message = (
        "Risk scan: " + "; ".join(str(x)[:100] for x in found)
        if found
        else "Risk scan: no blocker or duplicate"
    )
    return StepResult(
        {
            "risk_blocker": data.get("risk_blocker"),
            "risk_evidence_ids": data.get("risk_evidence_ids", []),
            "duplicate_product": data.get("duplicate_product"),
            "duplicate_evidence_ids": data.get("duplicate_evidence_ids", []),
        },
        [
            Call(
                "decision",
                "risk_scan",
                message,
                tool="agents.risk",
                latency_ms=ms,
                payload={"method": data.get("method")},
            ),
            *agent_calls(data, "/risk", ms),  # the duplicate/risk judge LLM calls (tokens and cost)
        ],
    )


def fallback_estimate(idea_text: str, scope_factor: float) -> dict[str, Any]:
    """Used when the Estimator agent is unreachable: the orchestrator's own marked heuristic."""
    est = heuristic_estimate(idea_text, scope_factor)
    return {"estimate": {**est, "method": "heuristic-v1 (orchestrator fallback)"}}


async def scorers_step(
    eng: Engine,
    idea_text: str,
    profile: dict[str, Any],
    evidence: list[dict[str, Any]],
    hours: float,
    niches: list[dict[str, Any]],
) -> StepResult:
    data, ms = await clients.request_json(
        "POST",
        f"{eng.cfg.agents_url}/score-all",
        json={
            "idea_text": idea_text,
            "profile": profile,
            "evidence": evidence,
            "estimated_hours": hours,
            "niches": niches,
        },
        timeout=60.0,
    )
    scores: list[dict[str, Any]] = data["scores"] if isinstance(data, dict) else data
    usage = data.get("usage", {}) if isinstance(data, dict) else {}
    scorer_calls = data.get("calls", []) if isinstance(data, dict) else []
    abstained = sum(1 for s in scores if s.get("abstained"))
    calls = [
        Call(
            "llm_call",
            "validation_scorers",
            f"Scored {len(scores)} dimensions in parallel ({abstained} abstained)",
            tool="agents.score_all",
            model=_model_of(scores),
            latency_ms=ms,
            payload={"scorers": scorer_calls} if scorer_calls else None,
            **usage_fields(usage),
        )
    ]
    for c in scorer_calls:
        if c.get("error"):
            calls.append(
                Call(
                    "decision",
                    str(c["agent"]),
                    str(c.get("message") or c["error"]),
                    tool="scorer.score",
                    latency_ms=int(c.get("latency_ms", 0)),
                    error=str(c["error"]),
                )
            )
    return StepResult(
        {"scores": scores, "features": data.get("features", {}) if isinstance(data, dict) else {}}, calls
    )


async def verdict_step(eng: Engine, payload: dict[str, Any]) -> StepResult:
    data, ms = await clients.request_json(
        "POST", f"{eng.cfg.verdict_url}/verdict", json=payload, timeout=15.0
    )
    sens = data.get("sensitivity", {})
    await eng.stamp_versions(data)
    return StepResult(
        {"verdict": data},
        [
            Call(
                "decision",
                "verdict_engine",
                f"Verdict {data['verdict']} (score {data['score']:.1f}, {data['stability']})",
                tool="verdict.evaluate",
                latency_ms=ms,
                payload={"verdict": data["verdict"], "score": data["score"], "stability": data["stability"]},
            ),
            Call(
                "decision",
                "verdict_engine",
                f"Sensitivity: {sens.get('flipped', 0)}/{sens.get('runs', 0)} perturbations flipped",
                stage="stability",
                payload={"sensitivity": sens},
            ),
        ],
    )


async def persist_step(
    eng: Engine, run: RunState, title: str, idea_text: str, source: str, result: dict[str, Any], cache: bool
) -> StepResult:
    data, ms = await clients.request_json(
        "POST",
        f"{eng.cfg.gateway_url}/internal/persist",
        json={
            "user_id": run.user_id,
            "title": title,
            "idea_text": idea_text,
            "source": source,
            "result": result,
            "cache": cache,
        },
        timeout=10.0,
        headers={"X-Internal-Token": eng.cfg.internal_token},
    )
    return StepResult(
        {"idea_id": data["idea_id"], "version": data["version"]},
        [
            Call(
                "tool_call",
                "history",
                f"Saved {data['idea_id']} v{data['version']} to history",
                tool="gateway.persist",
                latency_ms=ms,
            )
        ],
    )


# --------------------------------------------------------------------------------------------------
# Shared validation core (used by Validate and by every Discover idea)
# --------------------------------------------------------------------------------------------------
async def validate_core(
    eng: Engine,
    run: RunState,
    *,
    prefix: str,
    idea_id: str,
    title: str,
    idea_text: str,
    profile: StudentProfile,
    clarify_enabled: bool = False,
) -> dict[str, Any]:
    """Shared validation steps. Every step is keyed on its inputs so a clarification answer re-runs only
    the steps whose inputs actually changed (evidence retrieval is reused)."""
    p = profile.model_dump(mode="json")
    avail = profile.total_available_hours
    railed = await eng.step(
        run,
        f"{prefix}intake",
        "intake",
        "input_rail",
        lambda: rail_check(
            eng,
            {"title": title, "idea_text": idea_text},
            {"skills": profile.skills, "interests": profile.interests},
        ),
        inputs={"title": title, "idea_text": idea_text, "skills": profile.skills},
    )
    if railed["blocked"]:
        raise InputBlocked(
            "Input blocked by the injection guardrail: " + ", ".join(sorted(railed["blocked"]))
        )
    intake = {
        "title": _clean_text(railed["texts"]["title"]),
        "idea_text": _clean_text(railed["texts"]["idea_text"]),
    }
    p = {**p, "skills": railed["lists"]["skills"], "interests": railed["lists"]["interests"]}
    text = intake["idea_text"]
    context = clarify.idea_context(text, run.answers)

    ev = await eng.step(
        run,
        f"{prefix}evidence",
        "evidence",
        "kb_retriever",
        lambda: evidence_step(eng, text),
        on_fail="continue",
        default={"evidence": [], "n_sources": 0, "n_platforms": 0},
        inputs={"query": text},
        cacheable=True,
    )
    evidence = ev["evidence"]
    niches = ev.get("niches", [])

    factor = clarify.scope_factor(run.answers)
    est = (
        await eng.step(
            run,
            f"{prefix}estimate",
            "estimate",
            "estimator",
            lambda: estimate_step(eng, context, p, factor),
            on_fail="continue",
            default=fallback_estimate(context, factor),
            inputs={"context": context, "scope_factor": factor, "hours": avail},
            cacheable=True,
        )
    )["estimate"]
    hours = float(est["estimated_hours"])

    risk = await eng.step(
        run,
        f"{prefix}risk",
        "evidence",
        "risk_scan",
        lambda: risk_step(eng, text, evidence),
        on_fail="continue",
        default={"risk_blocker": None, "duplicate_product": None},
        inputs={"text": text, "evidence": evidence_fingerprint(evidence)},
        cacheable=True,
    )

    if clarify_enabled and clarify.SCOPE not in clarify.answered_ids(run.answers):
        question = clarify.scope_question(est, avail)
        if question:
            raise WaitClarification(question)

    scored = await eng.step(
        run,
        f"{prefix}scorers",
        "scorers",
        "validation_scorers",
        lambda: scorers_step(eng, context, p, evidence, hours, niches),
        inputs={
            "context": context,
            "profile": p,
            "evidence": evidence_fingerprint(evidence),
            "hours": hours,
            "niches": [(n.get("name"), n.get("trend_slope")) for n in niches],
        },
        cacheable=True,
    )

    verdict_payload = {
        "idea_id": idea_id,
        "run_id": run.run_id,
        "version": 1,
        "profile": p,
        "scores": scored["scores"],
        "n_sources": ev["n_sources"],
        "n_platforms": ev["n_platforms"],
        "estimated_hours": hours,
        "risk_blocker": risk.get("risk_blocker"),
        "duplicate_product": risk.get("duplicate_product"),
    }
    verdict = (
        await eng.step(
            run,
            f"{prefix}verdict",
            "verdict",
            "verdict_engine",
            lambda: verdict_step(eng, verdict_payload),
            inputs=verdict_payload,
        )
    )["verdict"]

    if clarify_enabled and clarify.TARGET_USER not in clarify.answered_ids(run.answers):
        question = clarify.target_user_question(text, verdict)
        if question:
            raise WaitClarification(question)

    return {
        **verdict,
        "title": intake["title"],
        "idea_text": text,
        "evidence": evidence,
        "estimated_hours": hours,
        "estimate": est,
        "risk_blocker": risk.get("risk_blocker"),
        "risk_evidence_ids": risk.get("risk_evidence_ids", []),
        "duplicate_product": risk.get("duplicate_product"),
        "duplicate_evidence_ids": risk.get("duplicate_evidence_ids", []),
    }


def _snapshot(run: RunState, profile: StudentProfile, result: dict[str, Any], source: str) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "user_id": run.user_id,
        "profile": profile.model_dump(mode="json"),
        "title": result["title"],
        "idea_text": result["idea_text"],
        "evidence": result["evidence"],
        "scores": result["scores"],
        "estimated_hours": result["estimated_hours"],
        "source": source,
        "objections": [],
        "risk_blocker": result.get("risk_blocker"),
        "duplicate_product": result.get("duplicate_product"),
        "n_sources": evidence_counts(result["evidence"], result["idea_text"])[0],
        "n_platforms": evidence_counts(result["evidence"], result["idea_text"])[1],
        "verdict": {k: v for k, v in result.items() if k in _VERDICT_KEYS},
    }


_VERDICT_KEYS = {
    "idea_id",
    "version",
    "run_id",
    "verdict",
    "stability",
    "score",
    "confidence",
    "gates",
    "weights",
    "thresholds",
    "scores",
    "weakest_dimension",
    "what_would_make_go",
    "sensitivity",
    "versions",
    "reason",
}


# --------------------------------------------------------------------------------------------------
# Workflows
# --------------------------------------------------------------------------------------------------
async def validate_workflow(eng: Engine, run: RunState) -> None:
    req = run.request
    profile = StudentProfile.model_validate(req["profile"])
    result = await validate_core(
        eng,
        run,
        prefix="",
        idea_id=req["idea_id"],
        title=req["title"],
        idea_text=req["idea_text"],
        profile=profile,
        clarify_enabled=True,
    )
    stored = await eng.step(
        run,
        "persist",
        "persist",
        "history",
        lambda: persist_step(eng, run, result["title"], result["idea_text"], "own", result, True),
        on_fail="continue",
        default={},
    )
    if stored.get("version"):
        result["version"] = stored["version"]

    run.result = result
    eng.store.save_snapshot(run.user_id, req["idea_id"], _snapshot(run, profile, result, "own"))
    eng.emit(run, "result", f"Verdict {result['verdict']}", payload={"verdict": result["verdict"]})
    eng.finish(run, RunStatus.COMPLETED)


async def discover_workflow(eng: Engine, run: RunState) -> None:
    req = run.request
    profile = StudentProfile.model_validate(req["profile"])
    wish = (req.get("niche_wish") or "").strip()
    railed = await eng.step(
        run,
        "intake",
        "intake",
        "input_rail",
        lambda: rail_check(
            eng, {"niche_wish": wish}, {"skills": profile.skills, "interests": profile.interests}
        ),
        inputs={"niche_wish": wish, "skills": profile.skills, "interests": profile.interests},
    )
    if railed["blocked"]:
        raise InputBlocked("Input blocked by the injection guardrail: niche_wish")
    profile = profile.model_copy(
        update={"skills": railed["lists"]["skills"], "interests": railed["lists"]["interests"]}
    )
    query = railed["texts"]["niche_wish"] or "devtools"

    async def niches_fn() -> StepResult:
        niches, ms1 = await clients.request_json("GET", f"{eng.cfg.kb_url}/niches", timeout=15.0)
        evidence, ms2 = await clients.request_json(
            "POST", f"{eng.cfg.kb_url}/search", json={"query": query, "top_k": 8}, timeout=15.0
        )
        return StepResult(
            {"niches": niches, "evidence": evidence},
            [
                Call(
                    "tool_call",
                    "niche_analyst",
                    f"Loaded {len(niches)} niches and {len(evidence)} evidence items for '{query}'",
                    tool="kb.niches+search",
                    latency_ms=ms1 + ms2,
                )
            ],
        )

    base = await eng.step(
        run,
        "niche_analysis",
        "niche_analysis",
        "niche_analyst",
        niches_fn,
        on_fail="continue",
        default={"niches": [], "evidence": []},
    )
    niches: list[dict[str, Any]] = base["niches"]
    evidence: list[dict[str, Any]] = base["evidence"]

    if len(evidence) < 3:

        async def scout_fn() -> StepResult:
            scouted_resp, ms = await clients.request_json(
                "POST",
                f"{eng.cfg.scouts_url}/scout",
                json={
                    "sources": ["github", "reddit", "hackernews"],
                    "query": query,
                    "limit": 8,
                    "ingest": True,
                },
                timeout=50.0,
            )
            found, ms2 = await clients.request_json(
                "POST", f"{eng.cfg.kb_url}/search", json={"query": query, "top_k": 8}, timeout=15.0
            )
            return StepResult(
                {"evidence": found},
                [
                    Call(
                        "tool_call",
                        "scout",
                        f"On-demand scouting added evidence ({len(found)} items now)",
                        tool="scouts.scout",
                        latency_ms=ms + ms2,
                        pages=int(scouted_resp.get("fetched", 0)) if isinstance(scouted_resp, dict) else 0,
                    )
                ],
            )

        scouted = await eng.step(
            run,
            "scouting",
            "scouting",
            "scout",
            scout_fn,
            on_fail="continue",
            default={"evidence": evidence},
        )
        evidence = scouted["evidence"]

    async def agent_call(path: str, payload: dict[str, Any], stage: str) -> dict[str, Any]:
        """POST to an agent endpoint and record each reported call (tokens, latency, fallback) live."""
        data, ms = await clients.request_json(
            "POST", f"{eng.cfg.agents_url}{path}", json=payload, timeout=90.0
        )
        for call in agent_calls(data, path, ms):
            eng.record_call(run, stage, call)
        return data  # type: ignore[no-any-return]

    async def ideation_fn() -> StepResult:
        """Bounded (<= 3 rounds) Ideator, Gap Analyst, Skeptic, Critic debate; one live event per call."""
        profile_json = profile.model_dump(mode="json")
        candidates: list[dict[str, Any]] = []
        revise: list[dict[str, Any]] = []
        debate_log: list[dict[str, Any]] = []
        rounds = 0
        for round_num in range(1, 4):
            rounds = round_num
            eng.check_cancel(run)
            eng.emit(run, "decision", f"Debate round {round_num}/3", stage="ideator", agent="debate")
            ideated = await agent_call(
                "/ideate",
                {
                    "profile": profile_json,
                    "niche_wish": query,
                    "niches": niches,
                    "evidence": evidence,
                    "revise": revise,
                },
                "ideator",
            )
            merged = {c["idea_id"]: c for c in candidates}
            merged.update({c["idea_id"]: c for c in ideated["ideas"]})
            candidates = list(merged.values())
            if not candidates:
                break
            gaps = await agent_call("/gap", {"candidates": candidates, "evidence": evidence}, "gap_analyst")
            skeptic = await agent_call(
                "/skeptic",
                {
                    "candidates": candidates,
                    "gaps": gaps["analyses"],
                    "evidence": evidence,
                    "profile": profile_json,
                },
                "skeptic",
            )
            resolved, ms = await clients.request_json(
                "POST",
                f"{eng.cfg.agents_url}/resolve",
                json={
                    "candidates": candidates,
                    "objections": skeptic["objections"],
                    "evidence": evidence,
                    "profile": profile_json,
                    "round": round_num,
                },
                timeout=30.0,
            )
            debate_log.extend(resolved["log"])
            kept = set(resolved["survivors"])
            dropped = resolved["dropped"]
            eng.record_call(
                run,
                "critic",
                Call(
                    "decision",
                    "critic",
                    f"Round {round_num}: {len(kept)} ideas survive, {len(dropped)} dropped"
                    + (f" ({dropped[0]['reason'][:80]})" if dropped else ""),
                    tool="agents.resolve",
                    latency_ms=ms,
                    payload={"log": resolved["log"]},
                ),
            )
            candidates = [c for c in candidates if c["idea_id"] in kept]
            revise = resolved["revise"]
            if not revise or not candidates:
                break
        return StepResult(
            {"ideas": candidates, "debate_log": debate_log, "rounds": rounds},
            [],
        )

    ideation = await eng.step(run, "ideation", "ideator", "debate", ideation_fn)
    candidates: list[dict[str, Any]] = ideation["ideas"]

    ranked: list[dict[str, Any]] = []
    for cand in candidates:
        local_id = cand["idea_id"]
        iid = f"{run.run_id}_{local_id}"  # globally unique idea id (agents number ideas gen_1..gen_n)
        try:
            result = await validate_core(
                eng,
                run,
                prefix=f"idea:{iid}:",
                idea_id=iid,
                title=cand["title"],
                idea_text=cand["text"],
                profile=profile,
            )
        except InputBlocked as exc:  # a generated idea carrying injected text is dropped, not the run
            ideation["debate_log"].append(
                {"round": 0, "idea_id": local_id, "status": "dropped_by_input_rail", "reason": str(exc)}
            )
            continue
        stored = await eng.step(
            run,
            f"idea:{iid}:persist",
            "persist",
            "history",
            lambda r=result, c=cand: persist_step(  # type: ignore[misc]
                eng, run, c["title"], c["text"], "generated", r, False
            ),
            on_fail="continue",
            default={},
        )
        if stored.get("version"):
            result["version"] = stored["version"]
        eng.store.save_snapshot(run.user_id, iid, _snapshot(run, profile, result, "generated"))
        ranked.append(
            {
                "idea_id": iid,
                "title": cand["title"],
                "text": cand["text"],
                "evidence_ids": cand.get("evidence_ids", []),
                "estimated_hours": result["estimated_hours"],
                "debate_log": [d for d in ideation["debate_log"] if d.get("idea_id") == local_id],
                "verdict": {k: v for k, v in result.items() if k in _VERDICT_KEYS},
            }
        )
    # Best verdict first (a gate-failed NO-GO can carry a high weighted score), then by score.
    ranked.sort(
        key=lambda item: (
            _VERDICT_ORDER.get(str(item["verdict"].get("verdict")), 9),
            -float(item["verdict"]["score"]),
        )
    )

    run.result = {"niches": niches[:3], "ideas": ranked, "debate_log": ideation["debate_log"]}
    eng.emit(run, "result", f"Discover ranked {len(ranked)} ideas", payload={"ideas": len(ranked)})
    eng.finish(run, RunStatus.COMPLETED)


WORKFLOWS = {"validate": validate_workflow, "discover": discover_workflow}
