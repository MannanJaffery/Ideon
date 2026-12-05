#!/usr/bin/env python
"""Regression gate over the stored eval baselines (used by the eval Job, Jenkins and CI).

Re-measures with the *deployed* configuration (env overrides such as T_GO/T_NO/FLOOR from the ConfigMap are
honoured by ``load_config``) and compares with ``eval/results``:

* retrieval: Recall@5 on the snapshot must stay >= baseline - tolerance (tolerance from the baseline file)
* verdict:   accuracy on the labelled set must not drop, and false-GO-on-NO-GO must not increase

Prints one ``EVAL_RESULT_JSON:{...}`` line (collected by scripts/check_eval.sh), exits 1 on regression.
Labels in eval/labelled_set.json are proposals pending human review; the gate protects against
regressions relative to the stored baseline, it does not claim ground-truth accuracy.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "schemas")]

from eval.retrieval.snapshot_eval import SNAPSHOT, measure  # noqa: E402
from eval.verdict_tuning import load_items, run_confusion  # noqa: E402
from services.kb.src.embeddings import HashedEmbedder  # noqa: E402
from services.verdict.src.config import load_config  # noqa: E402

RESULTS = ROOT / "eval" / "results"


def check_retrieval() -> dict[str, Any]:
    base = json.loads((RESULTS / "retrieval_baseline.json").read_text(encoding="utf-8"))
    gate = base["gate"]
    expected = base["configs"][gate["config"]][gate["metric"]]
    floor = expected - float(gate["tolerance"])
    if not SNAPSHOT.exists():
        return {"name": "retrieval", "passed": False, "detail": f"snapshot {SNAPSHOT} missing"}
    got = measure(HashedEmbedder())
    return {
        "name": "retrieval",
        "passed": got["recall_at_5"] >= floor,
        "recall_at_5": got["recall_at_5"],
        "mrr_at_5": got["mrr_at_5"],
        "baseline_recall_at_5": expected,
        "floor": round(floor, 4),
    }


def check_verdict() -> dict[str, Any]:
    base = json.loads((RESULTS / "verdict_tuning.json").read_text(encoding="utf-8"))["after"]
    cfg = load_config()
    got = run_confusion(cfg, load_items())
    ok = got["accuracy"] >= base["accuracy"] and got["false_go_on_nogo"] <= base["false_go_on_nogo"]
    return {
        "name": "verdict",
        "passed": ok,
        "thresholds": {"T_go": cfg.t_go, "T_no": cfg.t_no, "floor": cfg.floor},
        "accuracy": got["accuracy"],
        "baseline_accuracy": base["accuracy"],
        "false_go_on_nogo": got["false_go_on_nogo"],
        "baseline_false_go_on_nogo": base["false_go_on_nogo"],
    }


def main() -> int:
    checks = [check_retrieval(), check_verdict()]
    result = {
        "generated_at": datetime.now(UTC).isoformat(),
        "passed": all(c["passed"] for c in checks),
        "checks": checks,
    }
    print("EVAL_RESULT_JSON:" + json.dumps(result))
    for c in checks:
        print(f"{'PASS' if c['passed'] else 'FAIL'} {c['name']}: {json.dumps(c)}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
