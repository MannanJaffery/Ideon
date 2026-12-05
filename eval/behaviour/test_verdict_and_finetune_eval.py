"""C24: verdict tuning report is honest; fine-tune evaluation never invents numbers."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from eval import verdict_tuning as vt
from jobs.finetune import evaluate_models as ev
from services.verdict.src.config import VerdictConfig


def test_labelled_set_is_large_diverse_and_pending_human_review() -> None:
    items = vt.load_items()
    assert len(items) >= 30
    cats = {i["category"] for i in items}
    assert {"clear_go", "clear_no_go", "borderline", "thin_evidence"} <= cats
    assert {i["proposed_verdict"] for i in items} == set(vt.LABELS)
    assert all(i["labelled_by"] == "pending-human-review" and i["human_verdict"] is None for i in items)
    for i in items:
        assert set(i["scores"]) == {
            "demand_pain", "competition", "differentiation", "feasibility", "risk", "learning",
        }  # fmt: skip
        assert i["profile"]["goal"] in {"startup", "portfolio", "course_project"}


def test_tuning_reports_both_configs_and_is_not_trivially_perfect() -> None:
    items = vt.load_items()
    before = vt.run_confusion(vt.BEFORE_CFG, items)
    after = vt.run_confusion(VerdictConfig(), items)
    assert before["n"] == after["n"] == len(items)
    assert after["accuracy"] < 1.0 and before["accuracy"] < 1.0  # genuine disagreements are surfaced
    assert after["disagreements"] and "false_go_on_nogo" in after and "false_go_total" in after
    assert set(after["confusion_matrix"]) == set(vt.LABELS)
    assert sum(sum(r.values()) for r in after["confusion_matrix"].values()) == len(items)


def test_human_verdict_overrides_proposal_and_is_counted() -> None:
    item = dict(vt.load_items()[0], human_verdict="NO-GO")
    assert vt.label_of(item) == ("NO-GO", True)
    assert vt.label_of(vt.load_items()[0])[1] is False


def test_committed_tuning_results_match_a_fresh_run() -> None:
    saved = json.loads(vt.RESULTS.read_text(encoding="utf-8"))
    fresh = vt.run_confusion(vt.load_config())
    assert saved["after"]["accuracy"] == fresh["accuracy"]
    assert saved["labelled_set"]["human_verified"] == 0


# ----------------------------------------------------------------------------- fine-tune evaluation
def _row(i: int, score: float, checked: bool = True) -> dict[str, Any]:
    ev_ids = ["card_1#c0", "card_1#c1"]
    return {
        "idea_id": f"idea_{i}",
        "dimension": "demand_pain",
        "idea_text": "an idea",
        "evidence": [{"evidence_id": e, "card_id": "c", "source": "s", "quote": "q"} for e in ev_ids],
        "label": {"score": score, "reason": "human", "evidence_ids": ev_ids},
        "human_checked": checked,
        "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}],
    }


def _write_test_set(tmp: Path, rows: list[dict[str, Any]]) -> Path:
    (tmp / "test.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return tmp


def _backend(name: str, out: Callable[[list[dict[str, str]]], str]) -> Callable[[], ev.Backend]:
    return lambda: ev.Backend(name, lambda m: ev.Generation(out(m), 10.0, cost_usd=0.001))


def test_not_measured_when_no_human_checked_rows(tmp_path: Path) -> None:
    data = _write_test_set(tmp_path, [_row(1, 3.0, checked=False)])
    res = ev.evaluate({"base": _backend("b", lambda m: "{}")}, data)
    assert (
        res["status"] == "not_measured" and res["models"] == {} and "no_human_checked_rows" in res["reason"]
    )


def test_not_measured_when_any_backend_unavailable(tmp_path: Path) -> None:
    data = _write_test_set(tmp_path, [_row(1, 3.0)])

    def missing() -> ev.Backend:
        raise ev.BackendUnavailable("no GPU")

    res = ev.evaluate({"base": _backend("b", lambda m: "{}"), "fine_tuned": missing}, data)
    assert res["status"] == "not_measured" and res["unavailable"] == {"fine_tuned": "no GPU"}
    assert "models" in res and res["models"] == {}  # no partial numbers leak out
    partial = ev.evaluate(
        {"base": _backend("b", lambda m: "{}"), "fine_tuned": missing}, data, allow_partial=True
    )
    assert partial["status"] == "partial" and partial["models"]["fine_tuned"]["status"] == "not_measured"


def test_metrics_are_computed_from_predictions(tmp_path: Path) -> None:
    rows = [_row(1, 4.0), _row(2, 2.0), _row(3, 5.0)]
    data = _write_test_set(tmp_path, rows)

    def good(messages: list[dict[str, str]]) -> str:
        return json.dumps({"score": 4.0, "evidence_ids": ["card_1#c0"], "reason": "r"})

    def flaky(messages: list[dict[str, str]]) -> str:
        flaky.n += 1  # type: ignore[attr-defined]
        if flaky.n == 1:  # type: ignore[attr-defined]
            return "not json"
        return json.dumps({"score": 1.0, "evidence_ids": ["bogus#c0"], "reason": "r"})

    flaky.n = 0  # type: ignore[attr-defined]
    res = ev.evaluate(
        {
            "base": _backend("base", flaky),
            "fine_tuned": _backend("ft", good),
            "hosted": _backend("hosted", good),
        },
        data,
    )
    assert res["status"] == "measured" and res["label_quality"] == "human_checked"
    ft, base = res["models"]["fine_tuned"], res["models"]["base"]
    assert ft["mae"] == pytest.approx((0 + 2 + 1) / 3, abs=1e-3)  # |4-4|,|4-2|,|4-5|
    assert ft["within_1_pt"] == pytest.approx(2 / 3, abs=1e-3) and ft["valid_json_rate"] == 1.0
    assert ft["real_evidence_id_rate"] == 1.0
    assert base["valid_json_rate"] == pytest.approx(2 / 3, abs=1e-3) and base["real_evidence_id_rate"] == 0.0
    assert ft["avg_latency_ms"] == 10.0 and ft["cost_per_score_usd"] == 0.001
    assert res["failure_example"]["idea_id"] == "idea_2" and res["failure_example"]["abs_error"] == 2.0


def test_backend_errors_are_a_failed_run_with_the_cause_not_a_zero_score(tmp_path: Path) -> None:
    """Regression: a Colab run reported 'measured' with 0% valid JSON because every call raised silently."""
    data = _write_test_set(tmp_path, [_row(i, 3.0) for i in range(1, 6)])

    def broken(messages: list[dict[str, str]]) -> str:
        raise RuntimeError("CUDA out of memory")

    res = ev.evaluate({"base": _backend("base", broken)}, data)
    base = res["models"]["base"]
    assert base["status"] == "failed" and "mae" not in base and "CUDA out of memory" in base["first_error"]
    assert res["status"] == "partial"  # never reported as a clean measurement


def test_draft_labels_are_flagged_when_allowed(tmp_path: Path) -> None:
    data = _write_test_set(tmp_path, [_row(1, 3.0, checked=False)])
    res = ev.evaluate({"hosted": _backend("h", lambda m: "{}")}, data, allow_draft=True)
    assert res["label_quality"] == "groq_draft_NOT_human_checked"


def test_default_backends_unavailable_without_weights_or_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("FINETUNED_ADAPTER_PATH", raising=False)
    data = _write_test_set(tmp_path, [_row(1, 3.0)])
    res = ev.evaluate(ev.default_backends(), data)
    assert res["status"] == "not_measured" and "hosted" in res["unavailable"]


def test_committed_comparison_file_is_not_fabricated() -> None:
    saved = json.loads(ev.RESULTS.read_text(encoding="utf-8"))
    assert saved["status"] in {"not_measured", "measured", "partial", "failed"}
    for model in saved.get("models", {}).values():  # a failed or unmeasured model never carries metrics
        if model.get("status") in {"failed", "not_measured"}:
            assert "mae" not in model and "valid_json_rate" not in model
    if saved["status"] == "not_measured":
        assert saved["models"] == {} and "mae" not in json.dumps(saved)
