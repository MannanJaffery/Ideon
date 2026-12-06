"""Tests for M1 Gateway & M2 Persistence/Cache."""

from __future__ import annotations

from fastapi.testclient import TestClient
from ideon_schemas import (
    DimensionName,
    DimensionScore,
    GateStatus,
    GoalType,
    HardGates,
    SensitivityResult,
    StabilityLabel,
    VerdictLabel,
    VerdictResult,
)

from services.gateway.src.cache import VersionedCache
from services.gateway.src.db import make_session_factory
from services.gateway.src.main import app
from services.gateway.src.repositories.idea_repo import IdeaRepository

client = TestClient(app)


def test_auth_and_profile_flow() -> None:
    email = "student_test@ideon.dev"
    reg = client.post("/auth/register", json={"email": email, "password": "secretpassword"})
    if reg.status_code == 409:
        reg = client.post("/auth/login", json={"email": email, "password": "secretpassword"})
    assert reg.status_code == 200
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    prof_get = client.get("/profile", headers=headers)
    assert prof_get.status_code == 200
    v1 = prof_get.json()["profile_version"]

    prof_put = client.put(
        "/profile",
        headers=headers,
        json={
            "skills": ["python", "react", "fastapi"],
            "hours_per_week": 15,
            "weeks_available": 10,
            "team_size": 2,
            "compute": "laptop",
            "goal": GoalType.STARTUP.value,
            "interests": ["devtools"],
        },
    )
    assert prof_put.status_code == 200
    assert prof_put.json()["profile_version"] == v1 + 1


def test_versioned_cache_keys_and_hits() -> None:
    c = VersionedCache(redis_url="redis://nonexistent:6379/0")
    k1 = c.build_verdict_key(
        "Build a K8s linter", profile_version=1, rubric_version="r1", engine_version="m11@v1"
    )
    k2 = c.build_verdict_key(
        "Build a K8s linter", profile_version=2, rubric_version="r1", engine_version="m11@v1"
    )
    assert k1 != k2

    c.set_json(k1, {"verdict": "GO"})
    val, hit = c.get_json(k1)
    assert hit is True
    assert val == {"verdict": "GO"}
    assert c.hits == 1


def test_idea_history_and_compare() -> None:
    SessionTest = make_session_factory("sqlite:///:memory:")
    db = SessionTest()
    repo = IdeaRepository(db)

    for idx, idea_id in enumerate(["idea_a", "idea_b"], start=1):
        verdict = VerdictResult(
            idea_id=idea_id,
            version=1,
            run_id=f"run_{idx}",
            verdict=VerdictLabel.GO,
            stability=StabilityLabel.STABLE,
            score=75.0 + idx,
            confidence=0.8,
            gates=HardGates(
                evidence=GateStatus.PASS,
                feasibility=GateStatus.PASS,
                risk=GateStatus.PASS,
                duplicate=GateStatus.PASS,
            ),
            weights={
                "demand_pain": 25,
                "competition": 20,
                "differentiation": 20,
                "feasibility": 15,
                "risk": 15,
                "learning": 5,
            },
            thresholds={"T_go": 70, "T_no": 50, "floor": 1.5},
            scores=[
                DimensionScore(
                    dimension=DimensionName.DEMAND_PAIN,
                    score=4.0,
                    confidence=0.8,
                    evidence_ids=["card_1#c0"],
                    reason="Strong demand",
                    rubric_version="demand_pain@v3",
                    model="scorer-lora@v2",
                )
            ],
            sensitivity=SensitivityResult(runs=14, flipped=0),
        )
        repo.save_idea_verdict("u_1", f"Idea {idx}", f"Text {idx}", "own", verdict)

    ideas = repo.list_ideas("u_1")
    assert len(ideas) == 2
    assert len(repo.get_versions("idea_a")) == 1


def test_health_ready_metrics() -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert "ideon_cache_hits_total" in client.get("/metrics").text
