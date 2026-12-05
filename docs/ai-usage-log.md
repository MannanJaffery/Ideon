# AI-usage log

All production code, tests, manifests and documentation in this repository were written by an AI coding assistant
(Claude Code and, earlier, Antigravity) working from the course specification, with a single human author directing the
work, running the code and reviewing the results. This log records what the assistant did and what was checked or
changed. It lists only what is visible in the git history and the committed results files; it does not claim
review depth beyond that. The author should edit the "What the author changed" column to reflect their own review.

| Date | Tool | What was asked for | What the author changed / checked | Why |
| --- | --- | --- | --- | --- |
| 2026-12-04 | Antigravity | Architecture plan and module layout (M1-M14 -> folders) | Grouped M8/M9/M12 into `services/agents` and M6/M6i/M7 into `services/kb` (ADR-003) | Fewer containers for a laptop cluster |
| 2026-12-05 | Antigravity | Shared Pydantic schemas and the M11 verdict engine | Checked the specification's worked example (section 5.4) against the unit tests | Deterministic behaviour as specified |
| 2026-12-05 | Antigravity | M4 scouts, M5 tool layer, M6 knowledge base | Not recorded | First implementation, later reworked |
| 2026-12-05 | Claude Code | Backend hardening: orchestrator state/SSE/budgets, gateway auth/ownership, agent critic and scorer fallbacks | Reviewed through the test suites and an end-to-end run | Replace the first-pass implementations |
| 2026-12-05 | Claude Code | Data/ML: snapshot of 2,740 cards, retrieval evaluation, labelled verdict set, fine-tuning scripts and Colab notebooks | Labels are AI-drafted and **not human-verified**; fine-tuning **not run** | Offline evaluation assets; human review still pending |
| 2026-12-05 | Claude Code | React UI (discover, validate, verdict card, evidence drawer, challenge, history, compare, ops pages) with vitest and Playwright tests | Not recorded | User interface |
| 2026-12-05 | Claude Code | Platform: Dockerfiles, compose, Kubernetes manifests, GitHub Actions, Jenkinsfile, scripts, documentation | Commands were executed and their output checked (see README "Verification status"); the NetworkPolicy and rollout results depend on the cluster used | Make the deployment reproducible |
| 2026-12-05 | Claude Code | Corrected earlier documents that claimed unbuilt features (README, ADR numbers, contribution table) | Replaced invented figures with measured ones or "not measured" | Truthfulness |

Rules followed when using the assistant: no secrets in prompts or commits; generated numbers in documentation must
come from files under `eval/results/`; claims that could not be executed are stated as not verified in
`docs/known-limits.md`.
