"""Shared fixtures: isolated sqlite DB per test, authenticated client factory, httpx mocking helper."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from services.gateway.src import db as db_module
from services.gateway.src.config import settings
from services.gateway.src.main import app
from services.gateway.src.ratelimit import RateLimiter
from services.gateway.src.services import versions


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{tmp_path / 'gw.db'}")
    app.state.rate_limiter = RateLimiter()  # memory only, fresh counters per test
    versions.reset_cache()
    factory = db_module.make_session_factory(f"sqlite:///{tmp_path / 'gw.db'}")

    def _get_db() -> Iterator[Any]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[db_module.get_db] = _get_db
    app.state.session_factory = factory
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def register(client: TestClient, email: str, password: str = "password123") -> dict[str, str]:
    resp = client.post("/auth/register", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture()
def auth_headers(client: TestClient) -> dict[str, str]:
    return register(client, "alice@ideon.dev")


@pytest.fixture()
def mock_http(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[httpx.Request]]:
    """Replace ``httpx.AsyncClient`` inside gateway modules with one backed by a MockTransport."""

    def install(handler: Callable[[httpx.Request], httpx.Response], *modules: Any) -> list[httpx.Request]:
        seen: list[httpx.Request] = []
        real = httpx.AsyncClient

        def wrapped(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return handler(request)

        def factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = httpx.MockTransport(wrapped)
            return real(*args, **kwargs)

        for mod in modules:
            monkeypatch.setattr(mod.httpx, "AsyncClient", factory)
        return seen

    return install
