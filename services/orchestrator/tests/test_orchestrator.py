"""Tests for M3 Orchestrator state machines and budget approval gate."""

from __future__ import annotations

from fastapi.testclient import TestClient

from services.orchestrator.src.main import app

client = TestClient(app)


def test_orchestrator_budget_approval_gate() -> None:
    resp = client.post(
        "/validate",
        json={
            "run_id": "run_budget_test",
            "idea_id": "idea_b",
            "title": "Deep Search Idea",
            "idea_text": "Automated Kubernetes policy auditor",
            "profile": {
                "user_id": "u_1",
                "skills": ["python"],
                "hours_per_week": 10,
                "weeks_available": 12,
                "team_size": 1,
                "goal": "portfolio",
            },
            "deep_search": True,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "waiting_approval"
    assert data["pending_approval"]["action"] == "deep_search"

    decline = client.post("/runs/run_budget_test/approve", json={"approved": False})
    assert decline.status_code == 200
    assert decline.json()["status"] == "declined"


def test_orchestrator_health_and_ready() -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
