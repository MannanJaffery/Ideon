"""M11 Verdict Engine evaluation: before/after confusion matrices on the labelled scenario set.

    python -m eval.verdict_tuning      # writes eval/results/verdict_tuning.json

* Labels: ``human_verdict`` when the reviewer filled it, else the drafted ``proposed_verdict`` (reported as
  such).
* "before" = pre-tuning draft thresholds; "after" = the deployed rubrics/scoring_config.yaml.
* False-GO-on-NO-GO (the dangerous error) is reported separately from every other mistake.
* A threshold sweep is printed for information only. With a few dozen scenarios and unverified labels it is
  NOT used to rewrite the config (that would be fitting thresholds to the benchmark).
"""

from __future__ import annotations

import itertools
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from ideon_schemas import DimensionName, DimensionScore, GoalType, StudentProfile

from services.verdict.src.config import VerdictConfig, load_config
from services.verdict.src.engine import VerdictInput, evaluate_verdict

ROOT = Path(__file__).resolve().parents[1]
LABELLED = Path(__file__).resolve().parent / "labelled_set.json"
RESULTS = Path(__file__).resolve().parent / "results" / "verdict_tuning.json"
LABELS = ["GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"]
BEFORE_CFG = VerdictConfig(t_go=65.0, t_no=45.0, floor=1.0)


def load_items(path: Path = LABELLED) -> list[dict[str, Any]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    items: list[dict[str, Any]] = doc["items"]
    return items


def label_of(item: dict[str, Any]) -> tuple[str, bool]:
    """(label, human_verified)."""
    if item.get("human_verdict"):
        return str(item["human_verdict"]), True
    return str(item["proposed_verdict"]), False


def to_input(item: dict[str, Any]) -> VerdictInput:
    p = item["profile"]
    profile = StudentProfile(
        user_id="labelled",
        skills=p.get("skills", []),
        hours_per_week=p["hours_per_week"],
        weeks_available=p["weeks_available"],
        team_size=p["team_size"],
        goal=GoalType(p["goal"]),
    )
    scores = [
        DimensionScore(
            dimension=DimensionName(dim),
            score=float(val),
            confidence=float(item["confidence"]),
            evidence_ids=["card_1#c0"],
            reason="labelled scenario input",
            rubric_version=f"{dim}@v3",
            model="scenario-input",
        )
        for dim, val in item["scores"].items()
    ]
    return VerdictInput(
        idea_id=item["id"],
        run_id=f"labelled_{item['id']}",
        version=1,
        profile=profile,
        scores=scores,
        n_sources=int(item["n_sources"]),
        n_platforms=int(item["n_platforms"]),
        estimated_hours=float(item["estimated_hours"]),
        risk_blocker=item.get("risk_blocker"),
        duplicate_product=item.get("duplicate_product"),
    )


def run_confusion(cfg: VerdictConfig, items: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    items = items if items is not None else load_items()
    matrix: Counter[tuple[str, str]] = Counter()
    disagreements: list[dict[str, Any]] = []
    for item in items:
        human, _ = label_of(item)
        result = evaluate_verdict(to_input(item), cfg)
        pred = result.verdict.value
        matrix[(human, pred)] += 1
        if pred != human:
            disagreements.append(
                {"id": item["id"], "title": item["title"], "human": human, "predicted": pred,
                 "score": result.score, "category": item["category"]}
            )  # fmt: skip
    n = len(items)
    correct = sum(c for (h, p), c in matrix.items() if h == p)
    per_class: dict[str, dict[str, float | int | None]] = {}
    for lab in LABELS:
        tp = matrix[(lab, lab)]
        predicted = sum(c for (_, p), c in matrix.items() if p == lab)
        actual = sum(c for (h, _), c in matrix.items() if h == lab)
        per_class[lab] = {
            "support": actual,
            "precision": round(tp / predicted, 3) if predicted else None,
            "recall": round(tp / actual, 3) if actual else None,
        }
    return {
        "thresholds": {"T_go": cfg.t_go, "T_no": cfg.t_no, "floor": cfg.floor},
        "n": n,
        "accuracy": round(correct / n, 3),
        "false_go_on_nogo": matrix[("NO-GO", "GO")],
        "false_go_total": sum(c for (h, p), c in matrix.items() if p == "GO" and h != "GO"),
        "missed_go": sum(c for (h, p), c in matrix.items() if h == "GO" and p != "GO"),
        "confusion_matrix": {h: {p: matrix[(h, p)] for p in LABELS} for h in LABELS},
        "per_class": per_class,
        "disagreements": disagreements,
    }


def sweep(items: list[dict[str, Any]], top: int = 5) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for t_go, t_no, floor in itertools.product(
        [60.0, 62.5, 65.0, 67.5, 70.0, 72.5, 75.0], [40.0, 45.0, 50.0, 55.0], [1.0, 1.5, 2.0]
    ):
        if t_no >= t_go:
            continue
        r = run_confusion(VerdictConfig(t_go=t_go, t_no=t_no, floor=floor), items)
        rows.append(
            {
                "T_go": t_go,
                "T_no": t_no,
                "floor": floor,
                "accuracy": r["accuracy"],
                "false_go_on_nogo": r["false_go_on_nogo"],
                "false_go_total": r["false_go_total"],
            }
        )
    rows.sort(key=lambda r: (r["false_go_on_nogo"], r["false_go_total"], -r["accuracy"]))
    best = rows[0]["accuracy"]
    return {
        "informational_only": True,
        "configs_tried": len(rows),
        "top": rows[:top],
        "configs_tied_for_best_accuracy": sum(1 for r in rows if r["accuracy"] == best),
        "warning": "Small, partly unverified benchmark: do not rewrite thresholds from this sweep.",
    }


def main() -> int:
    items = load_items()
    verified = sum(1 for i in items if label_of(i)[1])
    after_cfg = load_config()
    before = run_confusion(BEFORE_CFG, items)
    after = run_confusion(after_cfg, items)
    out = {
        "labelled_set": {
            "path": "eval/labelled_set.json",
            "items": len(items),
            "human_verified": verified,
            "proposed_only": len(items) - verified,
            "labelled_by": sorted({i["labelled_by"] for i in items}),
            "status": "human_verified" if verified == len(items) else "proposed_labels_pending_human_review",
        },
        "before": before,
        "after": after,
        "sweep": sweep(items),
        "config_change": "none: rubrics/scoring_config.yaml left as deployed (labels not human-verified yet)",
    }
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    summary = {k: {kk: vv for kk, vv in v.items() if kk in ("accuracy", "false_go_on_nogo", "false_go_total")}
               for k, v in (("before", before), ("after", after))}  # fmt: skip
    print(json.dumps({"labelled_set": out["labelled_set"], **summary}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
