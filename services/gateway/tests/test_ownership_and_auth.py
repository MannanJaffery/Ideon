"""C1: ownership checks, SSE/system auth, config defaults, Alembic migrations."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from services.gateway.src import db as db_module
from services.gateway.src.config import GatewaySettings
from services.gateway.src.repositories.idea_repo import IdeaRepository
from services.gateway.src.repositories.run_repo import RunRepository
from services.gateway.src.routes import health as health_routes
from services.gateway.src.routes import runs as runs_routes

from .conftest import register
from .helpers import make_verdict, user_id_from_headers


def _save(client: TestClient, user_id: str, idea_id: str) -> None:
    session = client.app.state.session_factory()  # type: ignore[attr-defined]
    IdeaRepository(session).save_idea_verdict(
        user_id, f"Title {idea_id}", f"Text of {idea_id} is long enough", "own", make_verdict(idea_id)
    )
    session.close()


def test_ideas_and_compare_are_owner_scoped(client: TestClient) -> None:
    alice = register(client, "alice@ideon.dev")
    bob = register(client, "bob@ideon.dev")
    _save(client, user_id_from_headers(alice), "idea_a")
    _save(client, user_id_from_headers(alice), "idea_b")

    assert client.get("/ideas/idea_a/versions", headers=alice).status_code == 200
    assert client.get("/ideas/idea_a/versions", headers=bob).status_code == 404
    assert client.get("/ideas", headers=bob).json() == []
    params = {"a": "idea_a", "b": "idea_b"}
    assert client.get("/compare", params=params, headers=alice).status_code == 200
    assert client.get("/compare", params=params, headers=bob).status_code == 404
    body = {"claim_text": "demand claim text", "dimension": "demand_pain"}
    assert client.post("/ideas/idea_a/challenge", json=body, headers=bob).status_code == 404
    wi = {"change": "add feature", "dimension": "demand_pain", "delta": 1.0}
    assert client.post("/ideas/idea_a/whatif", json=wi, headers=bob).status_code == 404
    assert client.get("/ideas/idea_a/versions").status_code == 401


def test_run_routes_require_ownership_and_sse_accepts_query_token(
    client: TestClient, mock_http: Callable[..., Any]
) -> None:
    alice = register(client, "alice@ideon.dev")
    bob = register(client, "bob@ideon.dev")
    session = client.app.state.session_factory()  # type: ignore[attr-defined]
    RunRepository(session).register("run_x", user_id_from_headers(alice), "validate")
    session.close()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/events"):
            return httpx.Response(
                200,
                content=b'data: {"seq":1,"type":"done"}\n\n',
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(200, json={"run_id": "run_x", "status": "running"})

    mock_http(handler, runs_routes)
    token = alice["Authorization"].split()[1]

    assert client.get("/runs/run_x/events").status_code == 401
    assert client.get("/runs/run_x/events", params={"token": "garbage"}).status_code == 401
    assert client.get("/runs/run_x/events", headers=bob).status_code == 404
    ok = client.get("/runs/run_x/events", params={"token": token})
    assert ok.status_code == 200 and '"done"' in ok.text
    assert client.get("/runs/run_x/events", headers=alice).status_code == 200
    assert client.get("/runs/run_x", headers=bob).status_code == 404
    assert client.get("/runs/run_x", headers=alice).status_code == 200
    assert client.post("/runs/run_x/approve", json={"approved": True}, headers=bob).status_code == 404


def test_system_routes_need_auth_except_status(client: TestClient, mock_http: Callable[..., Any]) -> None:
    mock_http(lambda r: httpx.Response(200, json={}), health_routes)
    assert client.get("/system/status").status_code == 200
    assert client.get("/system/kb").status_code == 401
    assert client.get("/system/agentops").status_code == 401
    scout = {"sources": ["github"], "limit": 1}
    assert client.post("/system/scout", json=scout).status_code == 401
    headers = register(client, "alice@ideon.dev")
    assert client.post("/system/scout", json=scout, headers=headers).status_code == 200


def test_settings_defaults_cover_every_service(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.endswith("_URL") and name != "DATABASE_URL":
            monkeypatch.delenv(name)
    s = GatewaySettings()
    assert s.kb_url == "http://localhost:8003"
    assert s.tool_layer_url == "http://localhost:8002"
    assert s.scouts_url == "http://localhost:8008"
    assert s.agents_url == "http://localhost:8004"
    assert s.scorer_url == "http://localhost:8005"
    assert s.orchestrator_url == "http://localhost:8001"
    assert set(s.service_endpoints()) == {
        "orchestrator",
        "tool-layer",
        "kb",
        "agents",
        "scorer",
        "verdict",
        "agentops",
        "scouts",
    }


def test_alembic_upgrade_creates_every_table_without_drift(tmp_path: Path) -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    url = f"sqlite:///{tmp_path / 'mig.db'}"
    db_module.run_migrations(url)
    engine = create_engine(url)
    tables = set(inspect(engine).get_table_names())
    assert set(db_module.Base.metadata.tables) <= tables
    assert "alembic_version" in tables
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), db_module.Base.metadata)
    assert diff == []


def test_init_db_uses_create_all_for_sqlite(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'ca.db'}"
    db_module.init_db(url)
    assert "users" in inspect(create_engine(url)).get_table_names()
