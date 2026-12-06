"""Auth hardening (expiry, tampering, query-token scope) and SSE proxy ordering."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt
from fastapi.testclient import TestClient

from services.gateway.src.config import settings
from services.gateway.src.db import ProfileRow, UserRow
from services.gateway.src.repositories.run_repo import RunRepository
from services.gateway.src.routes import runs as runs_routes

from .conftest import register
from .helpers import user_id_from_headers


def token_for(user_id: str, *, secret: str | None = None, expires_in: int = 3600) -> str:
    payload = {"sub": user_id, "exp": datetime.now(UTC) + timedelta(seconds=expires_in)}
    return str(jwt.encode(payload, secret or settings.jwt_secret, algorithm=settings.jwt_algorithm))


def test_expired_tampered_foreign_and_orphaned_tokens_are_rejected(client: TestClient) -> None:
    headers = register(client, "alice@ideon.dev")
    uid = user_id_from_headers(headers)
    good = {"Authorization": f"Bearer {token_for(uid)}"}
    assert client.get("/auth/me", headers=good).status_code == 200

    expired = {"Authorization": f"Bearer {token_for(uid, expires_in=-60)}"}
    assert client.get("/auth/me", headers=expired).status_code == 401
    forged = {"Authorization": f"Bearer {token_for(uid, secret='another-secret-of-sufficient-length-32')}"}
    assert client.get("/auth/me", headers=forged).status_code == 401
    tampered = {"Authorization": "Bearer " + token_for(uid)[:-4] + "AAAA"}
    assert client.get("/auth/me", headers=tampered).status_code == 401
    ghost = {"Authorization": f"Bearer {token_for('u_deleted')}"}
    assert client.get("/auth/me", headers=ghost).json()["detail"] == "User not found"
    assert client.get("/auth/me", headers={"Authorization": "Basic abc"}).status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer "}).status_code == 401

    session = client.app.state.session_factory()  # type: ignore[attr-defined]
    session.query(ProfileRow).filter_by(user_id=uid).delete()  # FK child first, as in Postgres
    session.query(UserRow).filter_by(id=uid).delete()
    session.commit()
    session.close()
    assert client.get("/auth/me", headers=good).status_code == 401  # valid signature, user gone


def test_query_token_is_accepted_only_by_the_event_stream(client: TestClient) -> None:
    headers = register(client, "alice@ideon.dev")
    token = headers["Authorization"].split()[1]
    assert client.get("/ideas", params={"token": token}).status_code == 401
    assert client.get("/profile", params={"token": token}).status_code == 401
    assert client.get("/system/kb", params={"token": token}).status_code == 401


def test_event_stream_preserves_order_heartbeats_and_forwards_last_event_id(
    client: TestClient, mock_http: Callable[..., Any]
) -> None:
    alice = register(client, "alice@ideon.dev")
    session = client.app.state.session_factory()  # type: ignore[attr-defined]
    RunRepository(session).register("run_s", user_id_from_headers(alice), "validate")
    session.close()

    body = (
        'id: 1\ndata: {"seq": 1, "type": "stage"}\n\n'
        ": heartbeat\n\n"
        'id: 2\ndata: {"seq": 2, "type": "llm_call"}\n\n'
        'id: 3\ndata: {"seq": 3, "type": "done"}\n\n'
    )
    upstream: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        upstream.append(request)
        return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})

    mock_http(handler, runs_routes)
    token = alice["Authorization"].split()[1]
    resp = client.get("/runs/run_s/events", params={"token": token}, headers={"Last-Event-ID": "1"})

    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.text == body  # bytes and order untouched, heartbeat comment included
    ids = [ln for ln in resp.text.splitlines() if ln.startswith("id: ")]
    assert ids == ["id: 1", "id: 2", "id: 3"] and resp.text.rstrip().endswith('"type": "done"}')
    assert upstream[0].headers["last-event-id"] == "1"
    assert "token" not in str(upstream[0].url)  # the JWT never travels to the orchestrator
    assert upstream[0].url.path == "/runs/run_s/events"
