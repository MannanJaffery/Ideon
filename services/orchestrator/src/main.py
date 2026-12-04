"""M3 Orchestrator: Discover & Validate state machines with SSE streaming, budgets, and traces."""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from ideon_schemas import (
    EvidenceItem,
    StudentProfile,
    TraceKind,
    TraceRecord,
)
from pydantic import BaseModel

KB_URL = os.getenv("KB_URL", "http://kb:8003")
AGENTS_URL = os.getenv("AGENTS_URL", "http://agents:8004")
VERDICT_URL = os.getenv("VERDICT_URL", "http://verdict:8006")
AGENTOPS_URL = os.getenv("AGENTOPS_URL", "http://agentops:8007")
SCOUTS_URL = os.getenv("SCOUTS_URL", "http://scouts:8008")
MAX_COST_USD = float(os.getenv("MAX_COST_USD_PER_RUN", "0.25"))

app = FastAPI(title="Ideon M3 Orchestrator", version="0.1.0")


@dataclass
class RunState:
    run_id: str
    workflow: str
    status: str = "running"
    cost_usd: float = 0.0
    events: list[dict[str, Any]] = field(default_factory=list)
    result: Any = None
    pending_approval: dict[str, Any] | None = None
    clarifying_question: str | None = None
    context: dict[str, Any] = field(default_factory=dict)


_runs: dict[str, RunState] = {}
_idea_snapshots: dict[str, dict[str, Any]] = {}


class DiscoverStartRequest(BaseModel):
    run_id: str
    profile: StudentProfile
    niche_wish: str = ""


class ValidateStartRequest(BaseModel):
    run_id: str
    idea_id: str
    title: str
    idea_text: str
    profile: StudentProfile
    deep_search: bool = False


class AnswerPayload(BaseModel):
    answer: str


class ApprovePayload(BaseModel):
    approved: bool


class ChallengePayload(BaseModel):
    claim_text: str
    dimension: str


class WhatIfPayload(BaseModel):
    change: str
    dimension: str
    delta: float


async def _emit_trace(
    run_state: RunState,
    step_id: int,
    agent: str,
    kind: TraceKind,
    tool: str | None = None,
    cost_usd: float = 0.0002,
    latency_ms: int = 50,
    output: Any = "",
) -> None:
    run_state.cost_usd = round(run_state.cost_usd + cost_usd, 6)
    event = {
        "step_id": step_id,
        "agent": agent,
        "kind": kind.value,
        "tool": tool,
        "cost_usd": run_state.cost_usd,
        "status": run_state.status,
    }
    run_state.events.append(event)

    trace = TraceRecord(
        run_id=run_state.run_id,
        step_id=step_id,
        agent=agent,
        kind=kind,
        tool=tool,
        output=str(output)[:200],
        cost_usd=cost_usd,
        latency_ms=latency_ms,
    )
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            await client.post(f"{AGENTOPS_URL}/trace", json=trace.model_dump(mode="json"))
    except Exception:
        pass


async def _run_validate_pipeline(run: RunState, req: ValidateStartRequest) -> None:
    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=15.0) as client:
        # Step 1: Intake
        await _emit_trace(run, 1, "intake", TraceKind.DECISION, output="Intake complete")

        # Step 2: Evidence retrieval from M6
        evidence: list[EvidenceItem] = []
        try:
            kb_resp = await client.post(f"{KB_URL}/search", json={"query": req.idea_text, "top_k": 8})
            if kb_resp.status_code == 200:
                evidence = [EvidenceItem.model_validate(item) for item in kb_resp.json()]
        except Exception:
            pass
        await _emit_trace(run, 2, "kb_retriever", TraceKind.TOOL_CALL, tool="search_kb", output=len(evidence))

        # Budget approval gate if deep_search requested or cost exceeds cap
        if req.deep_search and run.cost_usd + 0.30 > MAX_COST_USD:
            run.status = "waiting_approval"
            run.pending_approval = {
                "action": "deep_search",
                "estimated_cost_usd": 0.30,
                "reason": "Deep multi-source scouting exceeds default run budget ($0.25).",
            }
            run.context = {
                "req": req.model_dump(mode="json"),
                "evidence": [e.model_dump(mode="json") for e in evidence],
            }
            await _emit_trace(
                run, 3, "budget_gate", TraceKind.DECISION, cost_usd=0.0, output="waiting_approval"
            )
            return

        # Step 3: M9 Parallel Scorers
        scores = []
        try:
            sc_resp = await client.post(
                f"{AGENTS_URL}/score-all",
                json={
                    "idea_text": req.idea_text,
                    "profile": req.profile.model_dump(mode="json"),
                    "evidence": [e.model_dump(mode="json") for e in evidence],
                    "estimated_hours": min(req.profile.total_available_hours * 0.8, 80.0),
                },
            )
            if sc_resp.status_code == 200:
                scores = sc_resp.json()
        except Exception:
            pass
        await _emit_trace(run, 3, "validation_scorers", TraceKind.LLM_CALL, tool="score_all", cost_usd=0.0012)

        # Step 4: M11 Deterministic Verdict Engine
        n_sources = len({e.card_id for e in evidence})
        n_platforms = len({e.source for e in evidence})
        verdict_payload = {
            "idea_id": req.idea_id,
            "run_id": run.run_id,
            "version": 1,
            "profile": req.profile.model_dump(mode="json"),
            "scores": scores,
            "n_sources": n_sources,
            "n_platforms": n_platforms,
            "estimated_hours": min(req.profile.total_available_hours * 0.8, 80.0),
        }
        try:
            vrd_resp = await client.post(f"{VERDICT_URL}/verdict", json=verdict_payload)
            vrd_resp.raise_for_status()
            verdict_data = vrd_resp.json()
        except Exception as exc:
            run.status = "failed"
            run.result = {"error": str(exc)}
            return

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        await _emit_trace(
            run,
            4,
            "verdict_engine",
            TraceKind.DECISION,
            cost_usd=0.0,
            latency_ms=elapsed_ms,
            output=verdict_data["verdict"],
        )
        run.status = "completed"
        run.result = verdict_data
        _idea_snapshots[req.idea_id] = {
            "req": req.model_dump(mode="json"),
            "evidence": [e.model_dump(mode="json") for e in evidence],
            "verdict": verdict_data,
        }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "orchestrator"}


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready"}


@app.post("/discover")
async def start_discover(req: DiscoverStartRequest) -> dict[str, Any]:
    run = RunState(run_id=req.run_id, workflow="discover")
    _runs[req.run_id] = run

    async with httpx.AsyncClient(timeout=20.0) as client:
        niches: list[dict[str, Any]] = []
        evidence: list[dict[str, Any]] = []
        query = req.niche_wish.strip() or "devtools"
        try:
            n_resp = await client.get(f"{KB_URL}/niches")
            if n_resp.status_code == 200:
                niches = n_resp.json()
            e_resp = await client.post(f"{KB_URL}/search", json={"query": query, "top_k": 8})
            if e_resp.status_code == 200:
                evidence = e_resp.json()
        except Exception:
            pass

        # On-demand scout if KB has < 3 matching items for this niche wish
        if len(evidence) < 3:
            try:
                await client.post(
                    f"{SCOUTS_URL}/scout",
                    json={
                        "sources": ["github", "reddit", "hackernews"],
                        "query": query,
                        "limit": 8,
                        "ingest": True,
                    },
                    timeout=20.0,
                )
                e_resp2 = await client.post(f"{KB_URL}/search", json={"query": query, "top_k": 8})
                if e_resp2.status_code == 200:
                    evidence = e_resp2.json()
            except Exception:
                pass
            await _emit_trace(
                run, 1, "on_demand_scout", TraceKind.TOOL_CALL, tool="scouts", output=len(evidence)
            )

        await _emit_trace(run, 2, "niche_analyst", TraceKind.TOOL_CALL, tool="kb_niches")

        gen_ideas: list[dict[str, Any]] = []
        try:
            g_resp = await client.post(
                f"{AGENTS_URL}/generate",
                json={
                    "profile": req.profile.model_dump(mode="json"),
                    "niche_wish": query,
                    "niches": niches,
                    "evidence": evidence,
                },
            )
            if g_resp.status_code == 200:
                gen_ideas = g_resp.json().get("ideas", [])
        except Exception:
            pass
        await _emit_trace(run, 3, "ideator_skeptic_debate", TraceKind.LLM_CALL, output=len(gen_ideas))

        # Validate surviving ideas so Discover returns ranked ideas with verdicts
        ranked: list[dict[str, Any]] = []
        for cand in gen_ideas:
            v_req = ValidateStartRequest(
                run_id=f"{req.run_id}_{cand['idea_id']}",
                idea_id=cand["idea_id"],
                title=cand["title"],
                idea_text=cand["text"],
                profile=req.profile,
            )
            sub_run = RunState(run_id=v_req.run_id, workflow="validate")
            await _run_validate_pipeline(sub_run, v_req)
            ranked.append({**cand, "verdict": sub_run.result})
        ranked.sort(key=lambda item: float((item.get("verdict") or {}).get("score", 0.0)), reverse=True)

    run.status = "completed"
    run.result = {"niches": niches[:3], "ideas": ranked}
    return {"run_id": run.run_id, "status": run.status, "result": run.result}


@app.post("/validate")
async def start_validate(req: ValidateStartRequest) -> dict[str, Any]:
    run = RunState(run_id=req.run_id, workflow="validate")
    _runs[req.run_id] = run
    await _run_validate_pipeline(run, req)
    return {
        "run_id": run.run_id,
        "status": run.status,
        "cost_usd": run.cost_usd,
        "pending_approval": run.pending_approval,
        "result": run.result,
    }


@app.get("/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    run = _runs.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return {
        "run_id": run.run_id,
        "workflow": run.workflow,
        "status": run.status,
        "cost_usd": run.cost_usd,
        "events": run.events,
        "pending_approval": run.pending_approval,
        "result": run.result,
    }


@app.get("/runs/{run_id}/events")
async def stream_events(run_id: str) -> StreamingResponse:
    run = _runs.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")

    async def gen() -> Any:
        for ev in run.events:
            yield f"data: {json.dumps(ev)}\n\n"
            await asyncio.sleep(0.01)
        yield f"data: {json.dumps({'status': run.status, 'done': True})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/runs/{run_id}/answer")
async def answer_question(run_id: str, payload: AnswerPayload) -> dict[str, Any]:
    run = _runs.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    run.context["last_answer"] = payload.answer
    run.status = "completed"
    return {"run_id": run_id, "status": run.status}


@app.post("/runs/{run_id}/approve")
async def approve_run(run_id: str, payload: ApprovePayload) -> dict[str, Any]:
    run = _runs.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    run.pending_approval = None
    if not payload.approved:
        run.status = "declined"
        return {"run_id": run_id, "status": "declined"}

    req_data = run.context.get("req")
    if req_data:
        req = ValidateStartRequest.model_validate({**req_data, "deep_search": False})
        await _run_validate_pipeline(run, req)
    return {"run_id": run_id, "status": run.status, "result": run.result}


@app.post("/ideas/{idea_id}/challenge")
async def challenge_idea(idea_id: str, payload: ChallengePayload) -> dict[str, Any]:
    snap = _idea_snapshots.get(idea_id)
    if snap is None:
        raise HTTPException(status_code=404, detail="Idea snapshot not found")

    async with httpx.AsyncClient(timeout=10.0) as client:
        chk = await client.post(
            f"{AGENTS_URL}/check",
            json={
                "claims": [
                    {
                        "claim_id": f"chk_{uuid.uuid4().hex[:6]}",
                        "text": payload.claim_text,
                        "evidence_ids": [e["evidence_id"] for e in snap["evidence"][:1]],
                        "dimension": payload.dimension,
                    }
                ],
                "evidence": snap["evidence"],
            },
        )
        supported = bool(chk.json()["results"][0]["supported"]) if chk.status_code == 200 else False

        verdict_data = snap["verdict"]
        if supported:
            req_data = snap["req"]
            vrd = await client.post(
                f"{VERDICT_URL}/verdict",
                json={
                    "idea_id": idea_id,
                    "run_id": verdict_data["run_id"],
                    "version": verdict_data["version"] + 1,
                    "profile": req_data["profile"],
                    "scores": verdict_data["scores"],
                    "n_sources": len({e["card_id"] for e in snap["evidence"]}),
                    "n_platforms": len({e["source"] for e in snap["evidence"]}),
                    "estimated_hours": 80.0,
                    "accepted_objections": [payload.dimension],
                },
            )
            if vrd.status_code == 200:
                snap["verdict"] = vrd.json()
    return {"supported": supported, "verdict": snap["verdict"]}


@app.post("/ideas/{idea_id}/whatif")
async def apply_whatif(idea_id: str, payload: WhatIfPayload) -> dict[str, Any]:
    snap = _idea_snapshots.get(idea_id)
    if snap is None:
        raise HTTPException(status_code=404, detail="Idea snapshot not found")

    verdict_data = snap["verdict"]
    updated_scores = []
    for s in verdict_data["scores"]:
        sc = dict(s)
        if sc["dimension"] == payload.dimension:
            sc["score"] = min(5.0, round(sc["score"] + payload.delta, 2))
        updated_scores.append(sc)

    async with httpx.AsyncClient(timeout=10.0) as client:
        req_data = snap["req"]
        vrd = await client.post(
            f"{VERDICT_URL}/verdict",
            json={
                "idea_id": idea_id,
                "run_id": verdict_data["run_id"],
                "version": verdict_data["version"] + 1,
                "profile": req_data["profile"],
                "scores": updated_scores,
                "n_sources": len({e["card_id"] for e in snap["evidence"]}),
                "n_platforms": len({e["source"] for e in snap["evidence"]}),
                "estimated_hours": 80.0,
            },
        )
        vrd.raise_for_status()
        snap["verdict"] = vrd.json()
    return {"verdict": snap["verdict"]}
