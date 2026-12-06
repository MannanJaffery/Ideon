"""Tests for M10 Scoring Model service: honest baseline, model backend, schema retry, Groq fallback."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from ideon_schemas import DimensionName, DimensionScore

from services.scorer.src import main as scorer
from services.scorer.src.baseline import MODEL_NAME, score_dimension
from services.scorer.src.main import app
from services.scorer.src.rubrics import anchors_text, build_messages

client = TestClient(app)


def _ev(i: int, quote: str, source: str = "hackernews", card: str | None = None) -> dict[str, Any]:
    return {
        "evidence_id": f"card_{card or i}#c0",
        "card_id": f"card_{card or i}",
        "quote": quote,
        "source": source,
        "url": f"https://example.com/{i}",
    }


def _req(
    dim: str = "demand_pain", evidence: list[dict[str, Any]] | None = None, **feat: Any
) -> dict[str, Any]:
    return {
        "dimension": dim,
        "rubric_version": "v3",
        "idea_text": "Kubernetes NetworkPolicy visualizer for debugging egress rules",
        "evidence": evidence if evidence is not None else [],
        "features": feat,
    }


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SCORER_MODEL_PATH", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(scorer, "_model", None)
    monkeypatch.setattr(scorer, "_model_tried", False)
    monkeypatch.setattr(scorer, "_model_error", None)
    for k in scorer._metrics:
        scorer._metrics[k] = 0


def test_baseline_is_honestly_named_and_grounded() -> None:
    resp = client.post(
        "/score",
        json=_req(
            evidence=[
                _ev(1, "Debugging kubernetes egress NetworkPolicy rules is painful and hard to visualize.")
            ],
            n_sources=1,
        ),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["model"] == "heuristic-baseline@v1" == MODEL_NAME
    assert "lora" not in data["model"].lower()
    assert data["abstained"] is False and data["evidence_ids"] == ["card_1#c0"]
    assert data["features"]["complaint_count"] == 1


def test_scorer_abstains_without_evidence() -> None:
    resp = client.post("/score", json=_req(evidence=[]))
    assert resp.status_code == 200
    body = resp.json()
    assert body["abstained"] is True and body["evidence_ids"] == [] and body["score"] == 0.0
    assert "ideon_scorer_abstentions_total 1" in client.get("/metrics").text


def test_demand_uses_content_and_source_diversity() -> None:
    idea = "Kubernetes NetworkPolicy visualizer"
    strong = [
        _ev(i, f"kubernetes networkpolicy debugging is painful, I wish there was a visualizer #{i}", src)
        for i, src in enumerate(["hackernews", "reddit", "github", "hackernews", "reddit", "github"])
    ]
    weak = [_ev(1, "cooking recipes and pasta for beginners", "reddit")]
    hi = score_dimension("demand_pain", idea, strong, {"n_sources": 6, "n_platforms": 3, "trend_growth": 0.4})
    lo = score_dimension("demand_pain", idea, weak, {"n_sources": 1, "n_platforms": 1})
    assert hi["score"] >= 4.5 and lo["score"] <= 1.0
    assert hi["confidence"] > lo["confidence"] and hi["confidence"] <= 0.75
    # same evidence count, different content -> different scores (not evidence-count only)
    same_count = score_dimension("demand_pain", idea, weak * 6, {"n_sources": 6, "n_platforms": 3})
    assert same_count["score"] < hi["score"]


def test_feasibility_risk_competition_learning_signals() -> None:
    idea = "Scrape private user data with a real-time GPU pipeline"
    ev = [_ev(1, "Raised $5M Series A, launched competitor product on Product Hunt", "producthunt")]
    easy = score_dimension("feasibility", "Simple CLI tool", ev, {"hours_ratio": 0.4})
    hard = score_dimension("feasibility", idea, ev, {"hours_ratio": 1.8})
    assert easy["score"] > hard["score"]
    risky = score_dimension("risk", idea, ev, {"n_platforms": 1})
    safe = score_dimension("risk", "Official API aggregator, open source", ev, {"n_platforms": 1})
    assert risky["score"] < safe["score"]
    crowded = score_dimension("competition", "launched competitor product", ev * 9, {})
    assert crowded["score"] <= 2.0
    learn = score_dimension("learning", "Kubernetes operator with RAG and fine-tuning on Rust", ev, {})
    assert learn["score"] >= 3.5 and learn["features"]["new_skills_count"] >= 3
    for r in (easy, hard, risky, safe, crowded, learn):
        assert set(r["evidence_ids"]) <= {"card_1#c0"}


def test_prompt_contains_real_rubric_anchors() -> None:
    assert "Five or more independent sources" in anchors_text("demand_pain")
    msgs = build_messages(
        "demand_pain", "idea text here", [("card_1#c0", "reddit", "a quote")], {"n_sources": 1}
    )
    assert "Five or more independent sources" in msgs[0]["content"]
    assert "[card_1#c0] (reddit) a quote" in msgs[1]["content"] and "n_sources=1" in msgs[1]["content"]


class FakeModel:
    name = "scorer-model:fake"

    def __init__(self, outputs: list[str]) -> None:
        self.outputs = outputs
        self.calls = 0

    def generate(self, messages: list[dict[str, str]]) -> str:
        out = self.outputs[min(self.calls, len(self.outputs) - 1)]
        self.calls += 1
        return out


def _with_model(monkeypatch: pytest.MonkeyPatch, model: FakeModel) -> None:
    monkeypatch.setenv("SCORER_MODEL_PATH", "/models/fake.gguf")
    monkeypatch.setattr(scorer, "load_model_backend", lambda path, name=None: model)


GOOD = (
    '```json\n{"score": 4.0, "confidence": 0.8, '
    '"evidence_ids": ["card_1#c0", "card_bogus#c9"], "reason": "ok"}\n```'
)


def test_model_backend_served_when_path_set(monkeypatch: pytest.MonkeyPatch) -> None:
    model = FakeModel([GOOD])
    _with_model(monkeypatch, model)
    resp = client.post("/score", json=_req(evidence=[_ev(1, "x" * 30)]))
    body = resp.json()
    assert body["model"] == "scorer-model:fake" and body["score"] == 4.0
    assert body["evidence_ids"] == ["card_1#c0"]  # hallucinated id dropped
    assert client.get("/ready").json()["model"] == "scorer-model:fake"


def test_invalid_output_retried_once_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    model = FakeModel(["{bad json", GOOD])
    _with_model(monkeypatch, model)
    body = client.post("/score", json=_req(evidence=[_ev(1, "x" * 30)])).json()
    assert body["model"] == "scorer-model:fake" and model.calls == 2
    assert "ideon_scorer_retries_total 1" in client.get("/metrics").text


def test_groq_fallback_after_two_invalid_outputs(monkeypatch: pytest.MonkeyPatch) -> None:
    model = FakeModel(["{bad json"])
    _with_model(monkeypatch, model)
    hosted = DimensionScore(
        dimension=DimensionName.DEMAND_PAIN, score=3.5, confidence=0.7, evidence_ids=["card_1#c0"],
        reason="hosted", rubric_version="demand_pain@v3", model="groq/test",
    )  # fmt: skip
    with patch.object(scorer, "_groq_score", new=AsyncMock(return_value=hosted)):
        body = client.post("/score", json=_req(evidence=[_ev(1, "x" * 30)])).json()
    assert body["model"] == "groq/test" and model.calls == 2
    metrics = client.get("/metrics").text
    assert "ideon_scorer_fallbacks_total 1" in metrics and "ideon_scorer_retries_total 1" in metrics


def test_no_groq_key_falls_back_to_honest_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    _with_model(monkeypatch, FakeModel(["{bad json"]))
    body = client.post("/score", json=_req(evidence=[_ev(1, "painful slow broken workflow here")])).json()
    assert body["model"] == "heuristic-baseline@v1" and not body["model"].startswith("groq")
    assert "hosted fallback unavailable" in body["reason"]


def test_model_without_valid_evidence_ids_is_not_trusted(monkeypatch: pytest.MonkeyPatch) -> None:
    bad = '{"score": 5, "confidence": 0.9, "evidence_ids": ["nope#c1"], "reason": "made up"}'
    _with_model(monkeypatch, FakeModel([bad]))
    body = client.post("/score", json=_req(evidence=[_ev(1, "x" * 30)])).json()
    assert body["model"] == "heuristic-baseline@v1" and body["evidence_ids"] == ["card_1#c0"]


def test_model_load_failure_serves_baseline_and_reports(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCORER_MODEL_PATH", "/models/missing.gguf")

    def boom(path: str, name: str | None = None) -> Any:
        raise ImportError("llama_cpp not installed")

    monkeypatch.setattr(scorer, "load_model_backend", boom)
    ready = client.get("/ready").json()
    assert ready["model"] == "heuristic-baseline@v1" and "llama_cpp" in ready["model_load_error"]
    assert client.post("/score", json=_req(evidence=[_ev(1, "x" * 30)])).status_code == 200


@pytest.mark.asyncio
async def test_groq_score_parses_and_validates(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen["body"] = json.loads(request.content)
        content = '{"score": 3.5, "confidence": 0.7, "evidence_ids": ["card_1#c0"], "reason": "r"}'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        scorer.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    req = scorer.ScoreRequest.model_validate(_req(evidence=[_ev(1, "x" * 30)]))
    out = await scorer._groq_score(req)
    assert out is not None and out.model.startswith("groq/") and out.score == 3.5
    assert "Five or more independent sources" in seen["body"]["messages"][0]["content"]


@pytest.mark.asyncio
async def test_groq_score_reasoning_model_quirks_and_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    import httpx

    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    seen: list[dict[str, Any]] = []
    sleeps: list[float] = []

    async def fake_sleep(s: float) -> None:
        sleeps.append(s)

    monkeypatch.setattr(scorer.asyncio, "sleep", fake_sleep)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        if len(seen) == 1:
            return httpx.Response(429, headers={"retry-after": "2"}, json={})
        if "response_format" in body:
            return httpx.Response(400, json={"error": {"code": "json_validate_failed"}})
        content = 'Result: {"score": 3.0, "confidence": 0.6, "evidence_ids": ["card_1#c0"], "reason": "r"}'
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 40},
            },
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        scorer.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    req = scorer.ScoreRequest.model_validate(_req(evidence=[_ev(1, "x" * 30)]))
    out = await scorer._groq_score(req)
    assert out is not None and out.model == "groq/openai/gpt-oss-120b" and out.score == 3.0
    assert sleeps == [2.0] and seen[0]["max_tokens"] >= 1500 and seen[0]["reasoning_effort"] == "low"
    assert "response_format" not in seen[-1]
    assert scorer._metrics["groq_tokens_in"] == 100 and scorer._metrics["groq_tokens_out"] == 40


def test_baseline_reason_quotes_key_evidence_terms() -> None:
    quote = "Debugging kubernetes egress NetworkPolicy rules is painful and hard to visualize."
    resp = client.post(
        "/score",
        json=_req(
            evidence=[_ev(1, quote)], idea_text="A kubernetes NetworkPolicy visualizer for egress rules"
        ),
    )
    reason = resp.json()["reason"]
    assert reason.startswith("Heuristic baseline:") and 'Evidence: "Debugging kubernetes egress' in reason
    assert "networkpolicy" in reason and "kubernetes" in reason


def test_competition_without_on_topic_evidence_is_neutral_not_open_market() -> None:
    req = _req("competition", [_ev(1, "A bakery sells sourdough bread every morning near the harbour.")])
    resp = client.post("/score", json=req)
    assert resp.json()["score"] == 2.5
