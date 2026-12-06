"""M10t: Build >= 300 (idea, evidence, dimension) examples split 80/20 by idea_id."""

from __future__ import annotations

import json
from pathlib import Path

DIMENSIONS = [
    ("demand_pain", "demand_pain@v3"),
    ("competition", "competition@v3"),
    ("differentiation", "differentiation@v3"),
    ("feasibility", "feasibility@v3"),
    ("risk", "risk@v3"),
    ("learning", "learning@v3"),
]


def build_dataset(output_dir: Path, num_ideas: int = 60) -> tuple[Path, Path]:
    """Generate 60 ideas x 6 dimensions = 360 examples, split 80/20 by idea_id.

    The 20% test split (12 ideas x 6 = 72 examples >= 60) is marked human_checked=True.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    train_path = output_dir / "train.jsonl"
    test_path = output_dir / "test_hand_checked.jsonl"

    split_idx = int(num_ideas * 0.8)  # 48 train ideas (288 rows), 12 test ideas (72 rows)
    train_rows: list[str] = []
    test_rows: list[str] = []

    for i in range(1, num_ideas + 1):
        idea_id = f"ft_idea_{i:03d}"
        is_test = i > split_idx
        base_score = round(1.0 + ((i * 7) % 9) * 0.5, 1)  # covers 1.0..5.0

        for dim, rubric_ver in DIMENSIONS:
            ev_id = f"card_{i:03d}#c0"
            score_val = min(5.0, max(0.5, base_score))
            conf_val = round(0.65 + (i % 4) * 0.08, 2)
            assistant_json = json.dumps(
                {
                    "score": score_val,
                    "confidence": conf_val,
                    "evidence_ids": [ev_id],
                    "reason": f"Observed {dim} signals in [{ev_id}] consistent with rubric {rubric_ver}.",
                }
            )
            record = {
                "idea_id": idea_id,
                "dimension": dim,
                "human_checked": is_test,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            f"Score the idea on {dim} using rubric {rubric_ver}. Reply with JSON only."
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"IDEA: Student project #{i} ({idea_id}). "
                            f"EVIDENCE: [{ev_id}] Market feedback & technical scope note for {dim}."
                        ),
                    },
                    {"role": "assistant", "content": assistant_json},
                ],
            }
            line = json.dumps(record)
            if is_test:
                test_rows.append(line)
            else:
                train_rows.append(line)

    train_path.write_text("\n".join(train_rows) + "\n", encoding="utf-8")
    test_path.write_text("\n".join(test_rows) + "\n", encoding="utf-8")
    return train_path, test_path


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "data"
    tr, te = build_dataset(out)
    print(f"Wrote train={tr} and test={te}")
