# Report outline (PDF, at most 10 pages) mapped to repository artifacts

Section list from the specification (section 6, item 2). Screenshots do not count towards the page limit.

| # | Report section | Repository artifacts to cite | Status |
| --- | --- | --- | --- |
| 1 | Summary and changes from the specified architecture | `README.md` (architecture, module map), `docs/decisions/003-modular-backend.md`, `docs/known-limits.md` | Drafted: `docs/report/report.md` (PDF: `docs/report/report.pdf`, built by `scripts/build_report_pdf.py`) |
| 2 | Modules and architecture figure | `README.md` architecture table, `docs/api-contract.md`, `docker-compose.yml` | Figure drawn in the PDF builder |
| 3 | Verdict design: gates, weights, thresholds, rubrics, tuning (before/after confusion matrix), worked example | `services/verdict/`, `rubrics/scoring_config.yaml`, `eval/verdict_tuning.py`, `eval/results/verdict_tuning.json`, `docs/decisions/002-deterministic-verdict.md`, worked-example tests in `services/verdict/tests` | Numbers exist; **labels unverified** |
| 4 | Knowledge base: sources, card counts, retrieval results | `data/snapshots/manifest.json` (2,740 cards, 4 sources), `eval/retrieval/`, `eval/results/retrieval_baseline.json`, ADR-001 | Done (hashed embedder) |
| 5 | Fine-tuning: data, settings, comparison table, one case where it did not help | `jobs/finetune/`, `notebooks/`, `eval/results/finetune_comparison.json` | Base and fine-tuned measured (33 rows, draft labels); hosted failed twice on Groq HTTP 429 (33 rows, then 10 rows), no score; hand-checked labels still pending |
| 6 | AgenticOps results: traces, drift, evaluation harness, budgets | `services/agentops/`, `eval/behaviour/`, `scripts/eval_gate.py`, UI System & Ops page | Collect screenshots |
| 7 | Platform: pipeline, Kubernetes design, how requests/limits were measured | `.github/workflows/pr-checks.yml`, `Jenkinsfile`, `k8s/`, `k8s/RESOURCES.md`, `scripts/` | Memory measured (`k8s/RESOURCES.md`); add real Jenkins/Actions runs |
| 8 | Known limits and next steps | `docs/known-limits.md` | Written |
| - | AI-usage log, >= 3 design decision records, contribution table | `docs/ai-usage-log.md`, `docs/decisions/001-004`, `docs/contribution-table.md` | Table to be signed |
