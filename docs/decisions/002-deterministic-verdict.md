# ADR-002: Keep the verdict in deterministic Python (M11), not in an LLM

- **Status**: Accepted
- **Context**: An LLM judge can drift between runs and prompt edits, and cannot guarantee that hard gates (minimum
  independent sources, student hours, risk blocker, duplicate product) are enforced.
- **Options**: (1) end-to-end LLM verdict, (2) LLM-scored dimensions plus a deterministic rule engine.
- **Decision**: Option 2. `services/verdict` makes no model calls. Models only produce evidence-cited dimension scores;
  M11 applies the gates, the weighted score, T_go / T_no / floor thresholds, the confidence rule, the +/-20% weight and
  +/-1 score sensitivity check and the what-if search. The same input always gives the same verdict. Thresholds can be
  overridden from a Kubernetes ConfigMap (`T_GO`, `T_NO`, `FLOOR`, ... in `k8s/10-configmaps.yaml`).
- **Measured** (`eval/results/verdict_tuning.json`, 36 hand-authored scenarios in `eval/labelled_set.json`):

  | thresholds (T_go / T_no / floor) | accuracy | false GO on a NO-GO label | GO given to a non-GO label |
  | --- | --- | --- | --- |
  | before: 65 / 45 / 1.0 (initial draft) | 0.694 | 0 | 9 |
  | deployed: 70 / 50 / 1.5 (spec starting values) | 0.778 | 0 | 6 |

  **Caveat: all 36 labels are `proposed_verdict` drafts, none is human-verified** (`human_verified: 0`). The numbers
  show how the engine behaves against our own proposals, not ground-truth accuracy. A threshold sweep (84 configurations)
  found 75 / 55 scoring 0.917 on the same proposals; it was deliberately **not** applied because tuning thresholds on
  unverified labels would only fit the benchmark. Re-run `python -m eval.verdict_tuning` after the labels are reviewed.
- **Not measured**: agreement with real human judgement; the worked example of the spec (section 5.4) is covered by unit
  tests in `services/verdict/tests`, not by this table.
- **Cost**: explicit rubric schemas and a unit test for every gate and edge case.
- **AI use**: code drafted by an AI coding assistant; gate formulas were checked against the specification text.
