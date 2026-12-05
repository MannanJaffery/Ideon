"""C2: discover persistence, compare diff, versions, auth/me, weights, rate limits, cache key, validation."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
from fastapi.testclient import TestClient

from services.gateway.src.cache import VersionedCache, cache
from services.gateway.src.config import settings
from services.gateway.src.ratelimit import RateLimiter
from services.gateway.src.routes import runs as runs_routes
from services.gateway.src.services import versions

from .conftest import register
from .helpers import make_verdict, user_id_from_headers

PROFILE = {
    "skills": ["python", "  react  ", "python"],
    "hours_per_week": 10,
    "weeks_available": 10,
    "team_size": 1,
    "compute": "laptop",
    "goal": "startup",
    "interests": ["devtools"],
}


def test_register_validation_and_me(client: TestClient) -> None:
    assert client.post("/auth/register", json={"email": "a@b.dev", "password": "short"}).status_code == 422
    assert (
        client.post("/auth/register", json={"email": "not-an-email", "password": "longenough"}).status_code
        == 422
    )
    headers = register(client, "Mixed.Case@Ideon.dev")
    me = client.get("/auth/me", headers=headers).json()
    assert me["email"] == "mixed.case@ideon.dev"
    assert me["user_id"] == user_id_from_headers(headers)
    dup = client.post("/auth/register", json={"email": "mixed.case@ideon.dev", "password": "longenough"})
    assert dup.status_code == 409
    bad = client.post("/auth/login", json={"email": "mixed.case@ideon.dev", "password": "wrongpassword"})
    assert bad.status_code == 401
    assert client.get("/auth/me").status_code == 401


def test_profile_weights_follow_goal_and_inputs_are_cleaned(client: TestClient) -> None:
    headers = register(client, "alice@ideon.dev")
    put = client.put("/profile", headers=headers, json=PROFILE)
    assert put.status_code == 200
    assert put.json()["skills"] == ["python", "react"]
    startup = client.get("/profile/weights", headers=headers).json()
    assert startup["goal"] == "startup"
    assert startup["weights"]["demand_pain"] == 25.0
    assert abs(sum(startup["weights"].values()) - 100.0) < 1e-6
    client.put("/profile", headers=headers, json={**PROFILE, "goal": "course_project"})
    course = client.get("/profile/weights", headers=headers).json()
    assert course["weights"]["feasibility"] == 35.0
    assert client.put("/profile", headers=headers, json={**PROFILE, "hours_per_week": 0}).status_code == 422


def test_versions_and_compare_diff(client: TestClient) -> None:
    headers = register(client, "alice@ideon.dev")
    uid = user_id_from_headers(headers)
    session = client.app.state.session_factory()  # type: ignore[attr-defined]
    from services.gateway.src.repositories.idea_repo import IdeaRepository

    repo = IdeaRepository(session)
    repo.save_idea_verdict(
        uid,
        "Idea A",
        "Alpha idea text here",
        "own",
        make_verdict("idea_a", dim_scores={"demand_pain": 4.0, "competition": 3.0}),
    )
    repo.save_idea_verdict(
        uid,
        "Idea A",
        "Alpha idea text here",
        "own",
        make_verdict(
            "idea_a", version=1, run_id="run_2", dim_scores={"demand_pain": 4.5, "competition": 3.0}
        ),
        change="What-if: demand_pain +0.5",
    )
    repo.save_idea_verdict(
        uid,
        "Idea B",
        "Beta idea text here",
        "generated",
        make_verdict("idea_b", dim_scores={"demand_pain": 2.0, "learning": 5.0}),
    )
    session.close()

    versions_resp = client.get("/ideas/idea_a/versions", headers=headers).json()
    assert [v["version"] for v in versions_resp] == [1, 2]  # colliding version numbers are bumped
    assert versions_resp[1]["change"] == "What-if: demand_pain +0.5"
    assert versions_resp[1]["verdict"]["version"] == 2
    assert "change" not in versions_resp[0]

    cmp_resp = client.get("/compare", params={"a": "idea_a", "b": "idea_b"}, headers=headers).json()
    assert cmp_resp["idea_a"]["title"] == "Idea A" and cmp_resp["idea_a"]["version"] == 2
    assert cmp_resp["idea_b"]["verdict"]["idea_id"] == "idea_b"
    dims = {d["dimension"]: d for d in cmp_resp["dimensions"]}
    assert dims["demand_pain"] == {"dimension": "demand_pain", "a": 4.5, "b": 2.0, "delta": -2.5}
    assert dims["competition"]["b"] is None and dims["competition"]["delta"] is None
    assert dims["learning"]["a"] is None
    listing = client.get("/ideas", headers=headers).json()
    assert {i["id"]: i["source"] for i in listing} == {"idea_a": "own", "idea_b": "generated"}


def test_discover_returns_immediately_and_orchestrator_persists_generated_ideas(
    client: TestClient, mock_http: Callable[..., Any]
) -> None:
    headers = register(client, "alice@ideon.dev")
    client.put("/profile", headers=headers, json=PROFILE)
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"run_id": sent[-1]["run_id"], "status": "running"})

    mock_http(handler, runs_routes)
    resp = client.post("/discover", headers=headers, json={"niche_wish": "devtools"})
    assert resp.status_code == 200
    assert resp.json() == {"run_id": sent[0]["run_id"], "status": "running"}
    assert sent[0]["profile"]["user_id"] == user_id_from_headers(headers)
    assert client.get("/ideas", headers=headers).json() == []  # nothing stored until the run finishes

    # When the discover run finishes the orchestrator stores every ranked idea as source=generated.
    token = {"X-Internal-Token": settings.internal_token}
    for i in (1, 2):
        body = {
            "user_id": user_id_from_headers(headers),
            "title": f"Generated {i}",
            "idea_text": f"Generated idea text {i}",
            "source": "generated",
            "result": make_verdict(f"gen_{i}", run_id=sent[0]["run_id"]).model_dump(mode="json"),
        }
        assert client.post("/internal/persist", json=body, headers=token).status_code == 200
    listing = client.get("/ideas", headers=headers).json()
    assert sorted(i["id"] for i in listing) == ["gen_1", "gen_2"]
    assert all(i["source"] == "generated" and i["latest_verdict"] for i in listing)


def test_internal_persist_requires_token_and_versions(client: TestClient) -> None:
    headers = register(client, "alice@ideon.dev")
    bob = register(client, "bob@ideon.dev")
    body = {
        "user_id": user_id_from_headers(headers),
        "title": "Whatif idea",
        "idea_text": "Some idea text",
        "source": "own",
        "result": make_verdict("idea_w").model_dump(mode="json"),
        "change": "challenge removed",
    }
    assert client.post("/internal/persist", json=body).status_code == 401
    assert (
        client.post("/internal/persist", json=body, headers={"X-Internal-Token": "nope"}).status_code == 401
    )
    ok = {"X-Internal-Token": settings.internal_token}
    assert client.post("/internal/persist", json=body, headers=ok).json() == {
        "idea_id": "idea_w",
        "version": 1,
    }
    body["result"] = make_verdict("idea_w", version=2).model_dump(mode="json")
    assert client.post("/internal/persist", json=body, headers=ok).json()["version"] == 2
    foreign = {**body, "user_id": user_id_from_headers(bob)}
    assert client.post("/internal/persist", json=foreign, headers=ok).status_code == 403


def test_validate_cache_key_uses_live_versions_and_cache_hit(
    client: TestClient, mock_http: Callable[..., Any]
) -> None:
    cache._memory.clear()  # noqa: SLF001
    headers = register(client, "alice@ideon.dev")
    uid = user_id_from_headers(headers)
    client.put("/profile", headers=headers, json=PROFILE)

    state = {"engine": "m11@v7", "rubrics": "rub123", "prompts": "prm456"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.port == 8006:
            return httpx.Response(200, json={"status": "ok", "version": state["engine"]})
        if request.url.port == 8007:
            return httpx.Response(
                200, json={"bundle": {"rubrics": state["rubrics"], "prompts": state["prompts"]}}
            )
        return httpx.Response(200, json={"run_id": "run_v", "status": "running"})

    mock_http(handler, runs_routes, versions)
    token = {"X-Internal-Token": settings.internal_token}

    def orchestrator_finishes(user: str, idea_id: str, text: str) -> None:
        """What the orchestrator does at the end of a validate run."""
        result = make_verdict(idea_id, run_id="run_v").model_dump(mode="json")
        body = {"user_id": user, "title": "Cached idea", "idea_text": text, "result": result, "cache": True}
        assert client.post("/internal/persist", json=body, headers=token).status_code == 200

    text = "An idea that will be cached"
    body = {"title": "Cached idea", "idea_text": text, "idea_id": "idea_v"}
    first = client.post("/validate", headers=headers, json=body).json()
    assert first == {"run_id": first["run_id"], "status": "running", "cache_hit": False}
    orchestrator_finishes(uid, "idea_v", text)
    second = client.post("/validate", headers=headers, json=body).json()
    assert second["cache_hit"] is True and second["status"] == "completed"
    assert second["result"]["idea_id"] == "idea_v" and second["result"]["version"] == 1

    # Changing any real version component invalidates the cache.
    state["prompts"] = "prm999"
    versions.reset_cache()
    assert client.post("/validate", headers=headers, json=body).json()["cache_hit"] is False
    orchestrator_finishes(uid, "idea_v", text)
    assert client.post("/validate", headers=headers, json=body).json()["cache_hit"] is True
    # A profile change bumps profile_version and invalidates as well.
    client.put("/profile", headers=headers, json={**PROFILE, "hours_per_week": 12})
    assert client.post("/validate", headers=headers, json=body).json()["cache_hit"] is False
    # A different user never sees this user's cached verdict.
    bob = register(client, "bob@ideon.dev")
    client.put("/profile", headers=bob, json=PROFILE)
    other = client.post("/validate", headers=bob, json={**body, "idea_id": "idea_other"}).json()
    assert other["cache_hit"] is False
    # Re-using someone else's idea_id is rejected.
    assert client.post("/validate", headers=bob, json=body).status_code == 404


def test_cache_key_components() -> None:
    k = VersionedCache.build_verdict_key
    base = k("Idea", 1, "r", "e", user_id="u1", prompt_version="p")
    assert base != k("Idea", 1, "r", "e", user_id="u2", prompt_version="p")
    assert base != k("Idea", 1, "r2", "e", user_id="u1", prompt_version="p")
    assert base != k("Idea", 1, "r", "e2", user_id="u1", prompt_version="p")
    assert base != k("Idea", 1, "r", "e", user_id="u1", prompt_version="p2")
    assert base == k("  idea ", 1, "r", "e", user_id="u1", prompt_version="p")


def test_validate_input_validation(client: TestClient) -> None:
    headers = register(client, "alice@ideon.dev")
    client.put("/profile", headers=headers, json=PROFILE)
    assert (
        client.post(
            "/validate", headers=headers, json={"title": "x", "idea_text": "long enough idea text"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/validate", headers=headers, json={"title": "Ok title", "idea_text": "          \x00\x01  "}
        ).status_code
        == 422
    )
    bad_id = {"title": "Ok title", "idea_text": "long enough idea text", "idea_id": "../etc/passwd"}
    assert client.post("/validate", headers=headers, json=bad_id).status_code == 422
    assert client.post("/runs/run_1/answer", headers=headers, json={"answer": "   "}).status_code == 422
    claim = {"claim_text": "demand is low because x", "dimension": "not_a_dimension"}
    assert client.post("/ideas/idea_a/challenge", headers=headers, json=claim).status_code == 422


def test_rate_limiter_memory_per_key_and_auth_limit(client: TestClient) -> None:
    limiter = RateLimiter()
    assert all(limiter.check("user:a", 3)[0] for _ in range(3))
    allowed, retry = limiter.check("user:a", 3)
    assert not allowed and retry >= 1
    assert limiter.check("user:b", 3)[0]  # independent bucket per user

    client.app.state.rate_limiter = RateLimiter()  # type: ignore[attr-defined]
    original = (settings.rate_limit_rpm, settings.auth_rate_limit_rpm)
    settings.rate_limit_rpm, settings.auth_rate_limit_rpm = 3, 2
    try:
        alice = register(client, "alice@ideon.dev")  # auth bucket hit 1
        bob = register(client, "bob@ideon.dev")  # auth bucket hit 2
        blocked = client.post("/auth/login", json={"email": "alice@ideon.dev", "password": "password123"})
        assert blocked.status_code == 429 and "Retry-After" in blocked.headers
        for _ in range(3):
            assert client.get("/auth/me", headers=alice).status_code == 200
        assert client.get("/auth/me", headers=alice).status_code == 429
        assert client.get("/auth/me", headers=bob).status_code == 200  # other user unaffected
        assert client.get("/health").status_code == 200  # exempt
    finally:
        settings.rate_limit_rpm, settings.auth_rate_limit_rpm = original


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, int] = {}
        self.expires: dict[str, int] = {}

    def incr(self, key: str) -> int:
        self.store[key] = self.store.get(key, 0) + 1
        return self.store[key]

    def expire(self, key: str, seconds: int) -> None:
        self.expires[key] = seconds


class _Handle:
    def __init__(self, client: Any) -> None:
        self.client = client
        self.failed = False

    def get(self) -> Any:
        return None if self.failed else self.client

    def mark_failed(self) -> None:
        self.failed = True


def test_rate_limiter_uses_redis_and_falls_back_when_it_breaks() -> None:
    fake = _FakeRedis()
    limiter = RateLimiter(_Handle(fake))  # type: ignore[arg-type]
    assert limiter.check("user:a", 2)[0] and limiter.check("user:a", 2)[0]
    assert limiter.check("user:a", 2)[0] is False
    assert len(fake.store) == 1 and list(fake.expires.values()) == [61]

    class Broken(_FakeRedis):
        def incr(self, key: str) -> int:
            raise ConnectionError("down")

    handle = _Handle(Broken())
    degraded = RateLimiter(handle)  # type: ignore[arg-type]
    assert degraded.check("user:z", 1)[0] is True  # falls back to memory instead of erroring
    assert handle.failed is True
    assert degraded.check("user:z", 1)[0] is False
