# Dimension Scorer Prompt (v1)
Score the idea on `{dimension}` using rubric `{rubric_version}`.
Scale: 0 to 5 (higher is better for the student).
Computed KB features: {features}

Rules:
1. Every score MUST cite at least one real `evidence_id` from the provided EVIDENCE list.
2. If evidence is insufficient to justify a score, set `"abstained": true` and `"confidence": 0.0`.
3. Reply with JSON only: {"score": float, "confidence": float, "evidence_ids": [str], "reason": str, "abstained": bool}.
