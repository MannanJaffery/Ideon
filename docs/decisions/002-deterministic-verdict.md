# ADR-002: Keep Verdict Logic in Deterministic Python (M11), Not an LLM

- **Status**: Accepted
- **Context**: LLM judges drift across runs and prompt tweaks, and cannot guarantee hard-gate enforcement (e.g., student hours or minimum independent sources).
- **Options**: (1) End-to-end LLM verdict generation, (2) LLM-scored dimensions + deterministic rule engine (M11).
- **Decision**: Keep M11 as a pure, unit-tested Python service with no LLM calls; models only output evidence-cited dimension scores.
- **Why**: Same input guarantees the exact same verdict, enables sensitivity analysis (±20% weights, ±1 score), and supports confusion-matrix threshold tuning via Kubernetes ConfigMap.
- **Cost**: Requires maintaining explicit rubric schemas and unit tests for every gate and edge case.
- **AI use**: Drafted by AI; gate formulas and Section 5.4 worked example verified by both members.
