"""C11: traces with real tokens/latency/cost, budgets, registry, drift webhook, dashboard and /metrics."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from ideon_schemas import TraceKind, TraceRecord

from services.agentops.src import drift, main
from services.agentops.src.analytics import dashboard, prometheus
from services.agentops.src.registry import build_registry
from services.agentops.src.store import TraceStore
from services.gateway.src.services.versions import _hash_files


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    main.reset_state(tmp_path / "traces")
    yield TestClient(main.app)
    main.reset_state(tmp_path / "unused")


def rec(
    run_id: str = "run_1",
    step: int = 1,
    agent: str = "kb_retriever",
    kind: TraceKind = TraceKind.TOOL_CALL,
    **kw: Any,
) -> TraceRecord:
    return TraceRecord(run_id=run_id, step_id=step, agent=agent, kind=kind, **kw)


def post(client: TestClient, record: TraceRecord) -> None:
    assert client.post("/trace", json=record.model_dump(mode="json")).status_code == 200


# ------------------------------------------------------------------ traces
def test_trace_roundtrip_carries_real_tokens_latency_and_cost(client: TestClient) -> None:
    post(
        client,
        rec(
            agent="ideator",
            kind=TraceKind.LLM_CALL,
            tokens_in=1200,
            tokens_out=480,
            cost_usd=0.001087,
            latency_ms=830,
            model="llama-3.3-70b-versatile",
            retries=1,
        ),
    )
    got = client.get("/runs/run_1/trace").json()
    assert got[0]["tokens_in"] == 1200 and got[0]["cost_usd"] == 0.001087 and got[0]["latency_ms"] == 830
    assert got[0]["model"] == "llama-3.3-70b-versatile" and got[0]["retries"] == 1
    assert client.get("/runs/unknown/trace").status_code == 404


def test_store_survives_restart_and_skips_corrupt_lines(tmp_path: Path) -> None:
    store = TraceStore(tmp_path)
    store.add(rec("run_a", 1, cost_usd=0.1))
    store.add(rec("run_a", 2, cost_usd=0.2))
    with (tmp_path / "run_a.jsonl").open("a", encoding="utf-8") as fh:
        fh.write("{broken json\n")
    reborn = TraceStore(tmp_path)
    assert reborn.load_from_disk() == 1
    assert [r.step_id for r in reborn.get("run_a") or []] == [1, 2]
    assert reborn.get("nope") is None
    assert "../evil" not in "".join(p.name for p in tmp_path.iterdir())
    reborn.add(rec("../evil", 1))
    assert not list(tmp_path.parent.glob("*evil*"))


# ------------------------------------------------------------------ dashboard
def test_dashboard_counts_fallbacks_approvals_blocked_injections_and_cache(client: TestClient) -> None:
    traces = [
        rec(agent="input_rail", kind=TraceKind.DECISION, tool="agents.rail", input={"blocked_injections": 2}),
        rec(agent="input_rail", step=2, kind=TraceKind.DECISION, input={"blocked_injections": 0}),
        rec(
            step=3, agent="ideator-offline", kind=TraceKind.DECISION, model="heuristic-offline", latency_ms=5
        ),
        rec(
            step=4,
            agent="ideator",
            kind=TraceKind.LLM_CALL,
            tokens_in=1000,
            tokens_out=500,
            cost_usd=0.002,
            latency_ms=900,
        ),
        rec(step=5, agent="approval_gate", kind=TraceKind.DECISION, tool="approval.requested"),
        rec(step=6, agent="approval_gate", kind=TraceKind.DECISION, tool="approval.approved"),
        rec(step=7, agent="kb_retriever", latency_ms=40, cache_hit=True),
        rec(step=8, agent="kb_retriever", latency_ms=60),
        rec(
            step=9,
            agent="validation_scorers",
            kind=TraceKind.LLM_CALL,
            error="scorer HTTP 500",
            latency_ms=20,
        ),
        rec(
            step=10,
            agent="verdict_engine",
            kind=TraceKind.DECISION,
            tool="verdict.evaluate",
            input={"verdict": "GO"},
            latency_ms=10,
        ),
        rec("run_2", 1, agent="verdict_engine", kind=TraceKind.DECISION, input={"verdict": "NO-GO"}),
    ]
    for t in traces:
        post(client, t)
    dash = client.get("/dashboard").json()

    assert dash["total_runs"] == 2 and dash["total_steps"] == 11
    assert dash["blocked_injections"] == 2 and dash["approvals"] == 1 and dash["fallbacks"] == 1
    assert dash["errors"] == 1  # the scorer failure only; blocked injections are not "errors"
    assert dash["cache_hit_rate"] == 0.333  # 1 hit among kb_retriever x2 + validation_scorers x1
    assert (dash["tokens_in"], dash["tokens_out"]) == (1000, 500)
    assert dash["cost_per_verdict_usd"] == 0.001  # $0.002 over 2 verdicts
    assert dash["verdicts"] == {"GO": 1, "NO-GO": 1}
    assert dash["agent_avg_latency_ms"]["kb_retriever"] == 50.0
    assert dash["avg_latency_ms"] == pytest.approx(sum([5, 900, 40, 60, 20, 10]) / 6, abs=0.1)
    assert dash["latest_drift"] is None


def test_empty_dashboard_has_zeroes_not_errors() -> None:
    dash = dashboard([], 0, None)
    assert dash["total_runs"] == 0 and dash["cache_hit_rate"] == 0.0 and dash["cost_per_verdict_usd"] == 0.0
    assert "ideon_agentops_runs_total 0" in prometheus(dash, 0)


# ------------------------------------------------------------------ budgets
def test_budget_tracker_reports_spend_against_registered_limits(client: TestClient) -> None:
    limits = {"cost_usd": 0.01, "tokens": 2000, "pages": 20, "steps": 5}
    assert client.post("/budget/run_1", json=limits).json()["limits"] == limits
    post(client, rec(step=1, kind=TraceKind.LLM_CALL, tokens_in=800, tokens_out=100, cost_usd=0.004))
    ok = client.get("/budget/run_1").json()
    assert ok["status"] == "ok" and ok["spent"] == {"cost_usd": 0.004, "tokens": 900, "steps": 1}

    post(client, rec(step=2, kind=TraceKind.LLM_CALL, tokens_in=2000, tokens_out=0, cost_usd=0.009))
    post(client, rec(step=3, agent="approval_gate", tool="approval.requested"))
    over = client.get("/budget/run_1").json()
    assert (
        over["status"] == "exceeded" and over["exceeded"] == ["cost_usd", "tokens"] and over["approvals"] == 1
    )

    summary = client.get("/budget").json()
    assert summary["exceeded"] == ["run_1"] and summary["runs"] == 1 and summary["approvals"] == 1
    assert client.get("/budget/never-seen").status_code == 404
    assert client.post("/budget/run_x", json={"cost_usd": -1, "tokens": 1, "steps": 1}).status_code == 422
    assert "ideon_agentops_budgets_exceeded 1" in client.get("/metrics").text


# ------------------------------------------------------------------ registry
def test_registry_hashes_every_prompt_and_rubric(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "prompts").mkdir()
    (tmp_path / "rubrics").mkdir()
    (tmp_path / "prompts" / "ideator_v1.md").write_text("ideator prompt", encoding="utf-8")
    (tmp_path / "prompts" / "gap_analyst_v2.md").write_text("gap prompt", encoding="utf-8")
    (tmp_path / "rubrics" / "risk.yaml").write_text("dimension: risk\nversion: 4\n", encoding="utf-8")
    (tmp_path / "rubrics" / "scoring_config.yaml").write_text('version: "1.0"\n', encoding="utf-8")
    reg = build_registry(tmp_path)

    import hashlib

    prompts = {p["name"]: p for p in reg["prompts"]}
    assert prompts["gap_analyst"]["version"] == "v2" and prompts["ideator"]["version"] == "v1"
    assert prompts["ideator"]["sha256"] == hashlib.sha256(b"ideator prompt").hexdigest()
    assert prompts["ideator"]["sha"] == prompts["ideator"]["sha256"][:12]
    rubrics = {r["name"]: r["version"] for r in reg["rubrics"]}
    assert rubrics == {"risk": "v4", "scoring_config": "1.0"}

    before = reg["bundle"]["prompts"]
    (tmp_path / "prompts" / "ideator_v1.md").write_text("ideator prompt EDITED", encoding="utf-8")
    assert build_registry(tmp_path)["bundle"]["prompts"] != before  # any edit changes the bundle version


def test_registry_endpoint_lists_the_real_repo_assets_and_matches_the_gateway_hash(
    client: TestClient,
) -> None:
    reg = client.get("/registry").json()
    names = {p["name"] for p in reg["prompts"]}
    assert {"ideator", "gap_analyst", "skeptic", "critic", "scorer", "estimator"} <= names
    demand = next(r for r in reg["rubrics"] if r["name"] == "demand_pain")
    assert demand["version"] == "v3" and len(demand["sha256"]) == 64
    root = Path(__file__).resolve().parents[3]
    assert reg["bundle"]["prompts"] == _hash_files(sorted((root / "prompts").glob("*.md")))
    assert reg["bundle"]["rubrics"] == _hash_files(sorted((root / "rubrics").glob("*.yaml")))


# ------------------------------------------------------------------ drift
def kb_mock(stats: dict[str, Any], niches: list[dict[str, Any]] | None = None, status: int = 200) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/stats":
            return httpx.Response(status, json=stats)
        return httpx.Response(200, json=niches or [])

    return handler


def patch_kb(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    monkeypatch.setattr(
        drift, "kb_client", lambda timeout=8.0: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


def test_ingest_complete_computes_freshness_coverage_and_verdict_shift(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    for i, label in enumerate(["GO", "GO", "GO", "PIVOT"]):
        post(client, rec("run_old", i, agent="verdict_engine", input={"verdict": label}))
    patch_kb(
        monkeypatch,
        kb_mock({"total_cards": 100, "freshness_ratio": 0.9, "niches_covered": 5, "last_ingest_at": "t1"}),
    )
    first = client.post("/ingest-complete", json={"run_id": "ing_1", "source": "github"}).json()
    assert first["trigger"] == "ingest-complete" and first["freshness_ratio"] == 0.9
    assert first["niches_covered"] == 5 and first["alert"] is False and first["verdict_shift"] == 0.0
    assert first["verdict_counts"] == {"GO": 3, "PIVOT": 1} and first["ingest_run_id"] == "ing_1"
    assert "delta" not in first  # nothing to compare with yet

    for i in range(4):  # after the ingestion every new verdict is NO-GO: the distribution moved
        post(client, rec("run_new", i, agent="verdict_engine", input={"verdict": "NO-GO"}))
    patch_kb(
        monkeypatch,
        kb_mock({"total_cards": 130, "freshness_ratio": 0.6, "niches_covered": 2, "last_ingest_at": "t2"}),
    )
    second = client.post("/ingest-complete").json()
    assert second["delta"] == {"cards": 30, "niches": -3, "freshness": -0.3}
    assert second["verdict_shift"] == 1.0  # {GO .75, PIVOT .25} vs {NO-GO 1.0}: disjoint
    assert second["alert"] is True and len(second["alert_reasons"]) == 3
    assert any("freshness" in r for r in second["alert_reasons"])

    assert client.get("/dashboard").json()["latest_drift"]["trigger"] == "ingest-complete"
    assert len(client.get("/drift").json()) == 2
    metrics = client.get("/metrics").text
    assert "ideon_agentops_drift_alert 1" in metrics and "ideon_agentops_drift_verdict_shift 1.0" in metrics


def test_drift_reports_persist_across_restart(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    patch_kb(monkeypatch, kb_mock({"total_cards": 10}, niches=[{"name": "a"}, {"name": "b"}]))
    report = client.post("/ingest-complete").json()
    assert report["niches_covered"] == 2 and report["freshness_ratio"] is None  # unknown stays unknown
    assert "freshness" not in " ".join(report["alert_reasons"])
    reborn = main.AgentOpsState(main.state.store.dir)
    assert reborn.latest_drift is not None and reborn.latest_drift["total_cards"] == 10


def test_ingest_complete_returns_502_when_kb_is_down(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    patch_kb(monkeypatch, kb_mock({}, status=500))
    assert client.post("/ingest-complete").status_code == 502


def test_manual_drift_endpoint_stays_compatible(client: TestClient) -> None:
    body = {
        "total_cards": 100,
        "stale_cards": 40,
        "niches_covered": 2,
        "verdict_counts": {"GO": 1, "NO-GO": 3},
    }
    report = client.post("/drift", json=body).json()
    assert report["freshness_ratio"] == 0.6 and report["alert"] is True
    assert report["verdict_distribution"]["NO-GO"] == 0.75 and report["trigger"] == "manual"


def test_total_variation_and_distribution_helpers() -> None:
    assert drift.total_variation({}, {"GO": 1.0}) == 0.0
    assert drift.total_variation({"GO": 1.0}, {"GO": 1.0}) == 0.0
    assert drift.distribution({}) == {}
    assert drift.distribution({"GO": 1, "PIVOT": 1})["GO"] == 0.5


# ------------------------------------------------------------------ metrics
def test_metrics_endpoint_is_valid_prometheus_text_for_every_family(client: TestClient) -> None:
    post(client, rec(agent="ideator", kind=TraceKind.LLM_CALL, tokens_in=10, tokens_out=5, latency_ms=100))
    post(client, rec(step=2, agent="verdict_engine", input={"verdict": "GO"}))
    text = client.get("/metrics").text
    families = [
        "ideon_agentops_runs_total",
        "ideon_agentops_steps_total",
        "ideon_agentops_cost_usd_total",
        "ideon_agentops_cost_per_verdict_usd",
        "ideon_agentops_tokens_in_total",
        "ideon_agentops_tokens_out_total",
        "ideon_agentops_avg_latency_ms",
        "ideon_agentops_cache_hit_rate",
        "ideon_agentops_errors_total",
        "ideon_agentops_fallbacks_total",
        "ideon_agentops_approvals_total",
        "ideon_agentops_blocked_injections_total",
        "ideon_agentops_budgets_exceeded",
    ]
    for name in families:
        assert f"# TYPE {name} " in text and f"# HELP {name} " in text
    assert 'ideon_agentops_agent_avg_latency_ms{agent="ideator"} 100.0' in text
    assert 'ideon_agentops_verdicts_total{verdict="GO"} 1' in text
    for line in text.strip().splitlines():
        if not line.startswith("#"):
            name_part, value = line.rsplit(" ", 1)
            float(value)
            assert name_part.startswith("ideon_agentops_")
    json.dumps(client.get("/dashboard").json())  # dashboard is plain JSON


def test_health_and_ready(client: TestClient) -> None:
    assert client.get("/health").json()["service"] == "agentops"
    assert client.get("/ready").status_code == 200
