"""Fixtures: an in-process fake of every downstream service, an engine on a temp state dir."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from ideon_schemas import ClaimCheckRequest, DimensionName, DimensionScore, EvidenceItem, StudentProfile

from services.agents.src.contracts import Candidate
from services.agents.src.critic import verify_claims
from services.agents.src.debate import resolve_round
from services.agents.src.estimator import heuristic_estimate
from services.agents.src.rails import run_rail
from services.agents.src.risk import scan as scan_risk
from services.orchestrator.src import clients
from services.orchestrator.src.config import settings
from services.orchestrator.src.engine import Engine
from services.orchestrator.src.runtime import build_engine, set_engine
from services.verdict.src.config import VerdictConfig
from services.verdict.src.engine import VerdictInput, evaluate_verdict

PROFILE: dict[str, Any] = {
    "user_id": "u_1",
    "skills": ["python", "react"],
    "hours_per_week": 20,
    "weeks_available": 12,
    "team_size": 1,
    "compute": "laptop",
    "goal": "portfolio",
    "interests": ["devtools"],
}

QUOTES = [
    "Users complain that CI logs are noisy and slow to inspect for small teams.",
    "Teams already have an existing alternative tool for flaky tests but it is slow and hard to configure.",
    "Manual triage of failing builds is tedious and frustrating for student teams.",
    "Flaky tests waste hours every week and nobody trusts the red builds.",
]

IDEA_TEXT = (
    "A web app dashboard for students in small dev teams that summarises noisy CI logs and flags "
    "flaky tests using a small classifier."
)


def make_evidence(
    n_cards: int = 4, platforms: tuple[str, ...] = ("github", "hackernews")
) -> list[dict[str, Any]]:
    return [
        {
            "evidence_id": f"card_{i}#c0",
            "card_id": f"card_{i}",
            "quote": QUOTES[i % len(QUOTES)],
            "source": platforms[i % len(platforms)],
            "url": f"https://example.com/{i}",
            "retrieved_at": "2026-01-01T00:00:00+00:00",
            "score": 0.9 - i * 0.05,
        }
        for i in range(n_cards)
    ]


def make_scores(
    value: float = 4.0, ids: tuple[str, ...] = ("card_0#c0", "card_1#c0")
) -> list[dict[str, Any]]:
    return [
        DimensionScore(
            dimension=d,
            score=value,
            confidence=0.8,
            evidence_ids=list(ids),
            reason="grounded in evidence",
            rubric_version=f"{d.value}@v3",
            model="scorer-test",
        ).model_dump(mode="json")
        for d in DimensionName
    ]


class World:
    """Routes requests by host:port to simple handlers; records every call for assertions."""

    PORTS = {8000: "gateway", 8003: "kb", 8004: "agents", 8006: "verdict", 8007: "agentops", 8008: "scouts"}

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, Any]] = []
        self.overrides: dict[
            tuple[str, str, str], Callable[[httpx.Request], Awaitable[httpx.Response] | httpx.Response]
        ] = {}
        self.evidence = make_evidence()
        self.scores = make_scores()
        self.persisted: list[dict[str, Any]] = []
        self.versions: dict[str, int] = {}
        self.traces: list[dict[str, Any]] = []
        self.objections: list[dict[str, Any]] = []
        self.generated: dict[str, Any] = {
            "ideas": [
                {
                    "idea_id": "gen_1",
                    "title": "Flaky test hunter",
                    "text": IDEA_TEXT,
                    "evidence_ids": ["card_0#c0", "card_1#c0"],
                    "estimated_hours": 60,
                },
                {
                    "idea_id": "gen_2",
                    "title": "Log summariser",
                    "text": "A backend api that summarises build logs for student teams.",
                    "evidence_ids": ["card_1#c0", "card_2#c0"],
                    "estimated_hours": 50,
                },
            ],
            "debate_log": [{"round": 1, "idea_id": "gen_1", "status": "survived_critic"}],
        }

    @staticmethod
    def agent_call(agent: str, tokens_in: int, tokens_out: int) -> dict[str, Any]:
        return {
            "agent": agent,
            "model": "llama-3.3-70b-versatile",
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "latency_ms": 30,
            "offline": False,
            "fallback": False,
        }

    def count(self, service: str, path: str) -> int:
        return sum(1 for s, _, p, _ in self.calls if s == service and p == path)

    def override(self, service: str, method: str, path: str, handler: Any) -> None:
        self.overrides[(service, method, path)] = handler

    async def handle(self, request: httpx.Request) -> httpx.Response:
        service = self.PORTS.get(request.url.port or 0, "unknown")
        path = request.url.path
        body: Any = json.loads(request.content) if request.content else None
        self.calls.append((service, request.method, path, body))
        if (service, path) == ("gateway", "/internal/persist") and request.headers.get(
            "x-internal-token"
        ) != settings.internal_token:
            return httpx.Response(401, json={"detail": "bad internal token"})
        custom = self.overrides.get((service, request.method, path))
        if custom is not None:
            result = custom(request)
            return await result if asyncio.iscoroutine(result) else result  # type: ignore[no-any-return,return-value]
        return self.default(service, request.method, path, body)

    def default(self, service: str, method: str, path: str, body: Any) -> httpx.Response:
        if (service, path) == ("kb", "/search"):
            return httpx.Response(200, json=self.evidence)
        if (service, path) == ("kb", "/niches"):
            return httpx.Response(
                200,
                json=[
                    {
                        "name": "devtools",
                        "size": 12,
                        "trend_slope": 0.5,
                        "trend_status": "rising",
                        "monthly_series": [{"month": "2026-01", "mentions": 3}],
                        "gaps": [{"card_id": "card_0", "evidence_id": "card_0#c0", "problem": "noisy logs"}],
                    }
                ],
            )
        if (service, path) == ("agents", "/score-all"):
            return httpx.Response(
                200, json={"scores": self.scores, "usage": {"tokens_in": 900, "tokens_out": 300}}
            )
        if (service, path) == ("agents", "/ideate"):
            call = {
                "agent": "ideator",
                "model": "llama-3.3-70b-versatile",
                "tokens_in": 1200,
                "tokens_out": 500,
                "latency_ms": 40,
                "message": "Ideator proposed ideas",
                "offline": False,
                "fallback": False,
            }
            return httpx.Response(200, json={"ideas": self.generated["ideas"], "calls": [call]})
        if (service, path) == ("agents", "/gap"):
            call = {**self.agent_call("gap_analyst", 700, 300), "message": "Gap Analyst analysed ideas"}
            return httpx.Response(200, json={"analyses": [], "calls": [call]})
        if (service, path) == ("agents", "/skeptic"):
            call = {**self.agent_call("skeptic", 900, 250), "message": "Skeptic raised objections"}
            return httpx.Response(200, json={"objections": self.objections, "calls": [call]})
        if (service, path) == ("agents", "/estimate"):
            estimate = heuristic_estimate(body["idea_text"], body.get("scope_factor", 1.0))
            call = {
                "agent": "estimator-offline",
                "model": "heuristic-offline",
                "tokens_in": 0,
                "tokens_out": 0,
                "latency_ms": 2,
                "offline": True,
                "fallback": True,
                "error": "GROQ_API_KEY is not set",
                "message": f"Heuristic estimate {estimate['estimated_hours']:.0f}h (no LLM)",
            }
            return httpx.Response(200, json={"estimate": estimate, "calls": [call]})
        if (service, path) == ("agents", "/risk"):
            found = scan_risk(body["idea_text"], [EvidenceItem.model_validate(e) for e in body["evidence"]])
            return httpx.Response(200, json=found)
        if (service, path) == ("agents", "/rail"):
            return httpx.Response(200, json=run_rail(body["texts"], body["lists"]))
        if (service, path) == ("agents", "/check"):
            checked = verify_claims(
                ClaimCheckRequest(claims=body["claims"]),
                [EvidenceItem.model_validate(e) for e in body["evidence"]],
            )
            return httpx.Response(200, json=checked.model_dump(mode="json"))
        if (service, path) == ("agents", "/resolve"):
            result = resolve_round(
                [Candidate.model_validate(c) for c in body["candidates"]],
                body["objections"],
                [EvidenceItem.model_validate(e) for e in body["evidence"]],
                StudentProfile.model_validate(body["profile"]),
                round_num=body["round"],
            )
            return httpx.Response(200, json=result)
        if (service, path) == ("verdict", "/verdict"):
            inp = VerdictInput(
                idea_id=body["idea_id"],
                run_id=body["run_id"],
                version=body["version"],
                profile=StudentProfile.model_validate(body["profile"]),
                scores=[DimensionScore.model_validate(s) for s in body["scores"]],
                n_sources=body["n_sources"],
                n_platforms=body["n_platforms"],
                estimated_hours=body["estimated_hours"],
                risk_blocker=body.get("risk_blocker"),
                duplicate_product=body.get("duplicate_product"),
                accepted_objections=body.get("accepted_objections", []),
            )
            return httpx.Response(200, json=evaluate_verdict(inp, VerdictConfig()).model_dump(mode="json"))
        if (service, path) == ("gateway", "/internal/persist"):
            self.persisted.append(body)
            idea_id = body["result"]["idea_id"]
            self.versions[idea_id] = self.versions.get(idea_id, 0) + 1
            return httpx.Response(200, json={"idea_id": idea_id, "version": self.versions[idea_id]})
        if (service, path) == ("agentops", "/trace"):
            self.traces.append(body)
            return httpx.Response(200, json={"status": "recorded"})
        return httpx.Response(404, json={"detail": f"unmocked {service} {method} {path}"})


@pytest.fixture()
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    w = World()

    def fake_client(timeout: float = 15.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(w.handle), timeout=timeout)

    monkeypatch.setattr(clients, "new_client", fake_client)
    return w


@pytest.fixture()
def engine(tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    monkeypatch.setattr(settings, "retry_base_delay", 0.0)
    monkeypatch.setattr(settings, "state_dir", str(tmp_path / "state"))
    eng = build_engine(str(tmp_path / "state"), redis_url="")
    set_engine(eng)
    yield eng
    set_engine(None)


def new_validate_run(
    engine: Engine, run_id: str = "run_1", idea_id: str = "idea_1", text: str = IDEA_TEXT
) -> Any:
    return engine.new_run(
        run_id,
        "validate",
        "u_1",
        {
            "run_id": run_id,
            "idea_id": idea_id,
            "title": "CI log helper",
            "idea_text": text,
            "profile": PROFILE,
        },
    )


@pytest.fixture(autouse=True)
def _scripted_evidence_counts_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    """Scripted KB evidence is canned and not tailored to each test's idea text: count all of it."""
    monkeypatch.setenv("EVIDENCE_MIN_SHARED", "0")
