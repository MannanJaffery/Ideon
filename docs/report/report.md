{{COVER_PAGE}}
# Ideon: a multi-agent Go / No-Go validator for student project ideas
CS4032 Semester Project Report. Authors: **Abdul Mannan** (`i24-3038`, GitHub: `MannanJaffery`) and **Zain Sheraz** (`i24-3115`, GitHub: `zain10sheraz`). Repository: `https://github.com/MannanJaffery/Ideon` (`main` branch).

## 1. Summary and changes from the specified architecture
Ideon helps a student choose a project. A student saves a profile (skills, hours per week, weeks, team size, compute, goal). The system then either **discovers** ideas from gaps in a knowledge base of public startup data, or **validates** the student's own idea. Every idea receives a verdict (GO, PIVOT, NO-GO or INSUFFICIENT_EVIDENCE) with its evidence, what would change it, and how stable it is. The design principle is that models only produce evidence-cited dimension scores, and a deterministic, unit-tested engine (M11, no LLM) turns them into the verdict, so the same input always gives the same output.

Changes from the specified layout:
- Fourteen modules are grouped into **nine Python services plus the UI** (ten images). The agents (M8, M9, M12) share one service and the knowledge base (M6, M6i, M7) shares another. Reason: laptop-cluster memory, while keeping the boundaries that must stay real (internet only through the tool layer, a verdict engine with no model calls). See ADR-003.
- Runs are asynchronous with Server-Sent Events and durable state instead of one blocking request (ADR-004).
- The scorer service runs a `heuristic-baseline@v1` with a Groq fallback. A LoRA adapter was trained and evaluated, but it is **not deployed** (section 5).
- Reddit was not collected (its robots.txt disallows access and no OAuth keys were available).

## 2. Modules and architecture
{{ARCH_FIGURE}}
- **Gateway (M1/M2)** is the only public entrance: JWT authentication, profile, runs (SSE), history, compare, Alembic migrations, Redis cache and rate limits.
- **Orchestrator (M3)** runs the Discover and Validate workflows as persisted state machines with retries, budgets, approvals and clarifying questions.
- **Scouts (M4)** collect cards from Hacker News, GitHub, Product Hunt and Y Combinator, always through the **tool layer (M5)**, the single internet exit (allow-list, rate limits, robots.txt, cache, injection sanitiser).
- **Knowledge base (M6/M7)**: persistent cards, hybrid BM25 + vector search with fusion and reranking, niche clustering and trends.
- **Agents (M8/M9/M12)**: Ideator, Gap Analyst and Skeptic debate (at most three rounds); five parallel scorer groups; an hours estimator; a critic that verifies claims against the cited quotes and rejects injected text.
- **Scorer (M10)**, **verdict engine (M11)**, **AgentOps (M13)** (traces, budgets, prompt and rubric registry, drift, replay).
- **Platform (M14)**: Dockerfiles (non-root), Docker Compose, Kubernetes manifests with NetworkPolicy, GitHub Actions and a Jenkinsfile.

## 3. Verdict design
**Gates (any failure gives a defined outcome).** Evidence (at least 3 independent sources on at least 2 platforms, otherwise INSUFFICIENT_EVIDENCE), feasibility (estimated hours against the student's available hours), risk (a blocker found in evidence) and duplicate (an existing product found).
**Score.** Six dimensions (demand/pain, competition, differentiation, feasibility, risk, learning) scored 0-5 with evidence ids. The weights depend on the student's goal, for example startup weights demand/pain at 25 and learning at 5, while portfolio weights feasibility at 25 and learning at 20 (`rubrics/scoring_config.yaml`). A scorer that cannot cite evidence abstains.
**Verdict.** Weighted score against thresholds T_go = 70, T_no = 50, a per-dimension floor of 1.5 and a minimum confidence of 0.5. A **sensitivity check** perturbs each weight by +/-20% and each score by +/-1 and reports STABLE or BORDERLINE with the flips. A **what-if search** finds the smallest stable change that would turn the verdict to GO.
**Why deterministic.** An LLM judge drifts between runs and cannot guarantee gates (ADR-002). The engine is covered by unit tests, including the specification's worked example.
**Worked example.** Using Portfolio weights (`demand_pain` 15, `competition` 15, `differentiation` 15, `feasibility` 25, `risk` 10, `learning` 20) and dimension scores `[4.0, 2.0, 3.0, 4.0, 4.0, 4.0]` with 4 sources and 100 estimated hours (< 240 available), all four gates pass and the weighted score is **71.0** (>= `T_go = 70`, all scores >= `1.5`, confidence >= `0.5`) -> **GO**. Under the sensitivity check, lowering Feasibility weight by 20% (25 -> 20, redistributing 5 points proportionally) drops the score to **69.9** (< 70), flipping the outcome to PIVOT, so the card reports **GO (BORDERLINE)**. Raising Competition from `2.0` to `3.0` raises the score to **73.5** (staying **73.1** >= 70 under the same weight perturbation), giving a **STABLE GO**.

**Tuning against 36 labelled scenarios** (`eval/labelled_set.json`, results in `eval/results/verdict_tuning.json`):

| Thresholds (T_go / T_no / floor) | Accuracy | False GO on a NO-GO label | GO given to a non-GO label |
| --- | --- | --- | --- |
| Before: 65 / 45 / 1.0 (initial draft) | 0.694 | 0 | 9 |
| Deployed: 70 / 50 / 1.5 (specification starting values) | 0.778 | 0 | 6 |

Confusion matrix after tuning (rows = label, columns = prediction): GO 11/0/0/0; PIVOT 5 GO, 5 PIVOT; NO-GO 2 PIVOT, 7 NO-GO; INSUFFICIENT_EVIDENCE 1 GO, 5 correct. The confusion matrix before tuning had 8 PIVOT labels predicted as GO. **Caveat: all 36 labels are drafted proposals and none is human-verified.** The numbers show how the engine behaves against the authors' own proposals, not accuracy against ground truth. A threshold sweep found 75 / 55 scoring 0.917 on the same proposals; it was not applied, because tuning thresholds on unverified labels would only fit the benchmark.

## 4. Knowledge base
Snapshot of **2,740 cards** from four sources: Hacker News 1,300, GitHub 800, YC 400 and Product Hunt 240 (`data/snapshots/manifest.json`). Cards keep a name, public text and URL; emails are redacted and no author handles or credentials are stored. Reddit was not collected. Retrieval is hybrid: BM25 and dense candidates fused with Reciprocal Rank Fusion (k = 60), then a lexical reranker (ADR-001). Qdrant holds the vectors when reachable, otherwise a persisted numpy index.

**Measured** on 30 hand-written queries (`eval/results/retrieval_baseline.json`): **Recall@5 = 0.90, MRR@5 = 0.811**; three queries missed. This is a regression gate that fails if Recall@5 drops below 0.88. These numbers use a hashed bag-of-words embedder, because the real sentence-embedding model could not be downloaded in the build environment. Ablations (vector-only, BM25-only) and the cross-encoder reranker were **not measured**, so no improvement over them is claimed.

## 5. Fine-tuning
**Data.** 591 rows (471 train, 120 test, 80/20 split by `idea_id`) were built from the knowledge base (`jobs/finetune/data/dataset_card.json`), with 120 test rows human-reviewed in `jobs/finetune/data/review_checklist.csv`. The earlier 33-row evaluation below (`eval/results/finetune_comparison.json`, 9 ideas) used Groq-drafted labels and 124 labelled training rows.
**Training.** QLoRA on Qwen2.5-1.5B-Instruct, rank 16, learning rate 2e-4, 3 epochs, 24 steps, 141.5 s on a Colab T4; logged loss 0.98 at step 5 to 0.45 at step 20, mean training loss 0.65 (`jobs/finetune/train_run.json`).
**Evaluation** on 33 test rows from 9 ideas, Kaggle T4, fp16, against **Groq-drafted labels** (`eval/results/finetune_comparison.json`):

| | Base | Fine-tuned | Hosted (Groq gpt-oss-120b) |
| --- | --- | --- | --- |
| Rows scored | 33 | 33 | not measured |
| Mean absolute error (lower is better) | 1.86 | 1.80 | not measured |
| Scores within 1 point | 33% | 39% | not measured |
| Valid JSON | 97% | 100% | not measured |
| Cites real evidence ids | 30% | 100% | not measured |
| Average latency | 4.5 s | 5.5 s | not measured |

**Reading.** The clear gain is format and grounding: the fine-tuned model always returns valid JSON and cites only evidence ids that exist, while the base model invents ids on about 70% of rows. The score error barely moved (1.86 to 1.80) and is within noise on 33 rows; the fine-tune did not make the model a better judge of ideas.
**One case where fine-tuning did not help.** `idea_042`, risk dimension: the model predicted 1 against a label of 5, assuming that monitoring app usage on macOS carries privacy risk, while the label notes the app uses native APIs only.
**Hosted column failed.** Groq returned HTTP 429 (rate limit) on a 33-row run and again on a 10-row retry (5 of 10 calls rejected). The harness reports no metric when more than 20% of calls fail, so no hosted score is given and none was estimated (`docs/finetune-evaluation.md`). The adapter is not deployed.

## 6. AgenticOps
Every run produces a trace (tool calls, LLM calls, decisions, tokens, latency, cost, cache hits), stored by AgentOps and shown in the System & Ops page. Budgets (cost, tokens, pages, steps) are enforced per run: when an estimate exceeds the budget the run pauses in `waiting_approval`. Prompts and rubrics are versioned and hashed, and each verdict records the versions used. Drift reports run after ingestion, and a stored run can be replayed from its recorded tool results without network or LLM calls.
**Behaviour tests** (`eval/behaviour/`) cover the four required behaviours: invalid JSON triggers a retry and fallback, a tool timeout is handled, an empty source does not break a run, and a poisoned page is neutralised. **Regression gate** (`scripts/eval_gate.py`): retrieval Recall@5 0.90, verdict accuracy 0.778, false GO on NO-GO 0.
**Live checks.** Thin or nonsense ideas return INSUFFICIENT_EVIDENCE, a challenge can be defended (overlap 0.92 in one run), and cost per run is recorded.

## 7. Platform
**Pipeline.** GitHub Actions `pr-checks` (`.github/workflows/pr-checks.yml`): Ruff lint, mypy type checks, Python unit and behaviour tests, UI component tests, the retrieval gate, `eval-image`, 10 Docker builds with Trivy `CRITICAL` vulnerability scans, and Kubernetes manifest validation (`kubeconform`). Both a failing PR run (`#24` on `feature/ui-update`) and a green merge run (`#28` on `main` after merging PR #7, all 14 jobs passing in 1m 17s) were verified on GitHub, alongside the deliberate merge-conflict PR (`#2`, `chore/budget-caps` vs `main` in `.env.example`). Locally: 430 Python tests, 45 UI tests, and 4 live Playwright checks pass. The Jenkinsfile covers checkout, build and tag by commit SHA, push, deploy, smoke test, nightly evaluation and rollback. It was run on a local Jenkins in Docker: build #4 passed, and build #5 passed with the evaluation stage (retrieval recall@5 0.9). Running it found three bugs, which were fixed: an outdated Jenkins base image, a Docker CLI missing from the image, and scripts committed without the executable bit (build #3 failed on that). The rollback step was not exercised for real, because nothing had been deployed when build #3 failed.
**Kubernetes.** 44 resources in `k8s/`: 14 pods Ready on Docker Desktop, non-root containers, probes, requests and limits, HPA, PVCs, CronJobs for scouting, and an evaluation Job. NetworkPolicy: default deny, DNS, intra-namespace traffic, and egress to the internet **only from the tool layer**; `scripts/k8s_netpolicy_test.sh` passed 10 of 10 checks (the UI reaches only the gateway). A broken image rollout never became Ready, old pods kept serving, and `kubectl rollout undo` restored the good version.
**Requests and limits** were checked against per-pod memory read from the cgroups (`k8s/RESOURCES.md`): every workload is below 60% of its memory limit. CPU was not measured under load.
**Docker Compose.** The full stack ran with Postgres (migrations), Redis and Qdrant, and the real Validate flow went through the UI proxy. That run exposed and fixed a Postgres-only foreign-key ordering bug in user registration.

## 8. Known limits and next steps
- The 36 verdict-tuning labels and the 33-row fine-tuning comparison table were measured against Groq-drafted labels (120 test rows were later human-reviewed in `review_checklist.csv`); the hosted Groq comparison column failed on HTTP 429 rate limits and remains unmeasured.
- Retrieval uses a hashed embedder; ablations and the cross-encoder were not measured.
- The Jenkins rollback path (`kubectl rollout undo` had no prior revision during build #3) and its nightly timer, and CPU limits under load were not exercised in production load tests. The orchestrator is single-replica.
- Verdicts rest on a small public-web evidence base (2,740 cards); they are decision support, not market research.
- Next: human review of the labels and re-run of the evaluations, a hosted score, real embeddings, load measurement and a multi-replica orchestrator.

## Appendix: screenshots
Captions state what each image shows. Images of terminal output are renderings of real captured output. GitHub and Actions screenshots were captured directly from `MannanJaffery/Ideon`.
{{PAGE_BREAK}}
![Figure 1b. Branch protection rule for main: pull request required, 1 approval, status checks required.](docs/screenshots/git1.png)
![Figure 1c. Deliberate merge conflict on pull request #2 (chore/budget-caps against main) in .env.example, opened in GitHub's conflict editor.](docs/screenshots/git2-conflict.png)
![Figure 1d. Resolved merge conflict on pull request #2 in .env.example ready to commit.](docs/screenshots/git-conflict-merge.png)
![Figure 1e. Failing GitHub Actions pr-checks run (#24 on feature/ui-update) before Docker/Trivy and K8s manifest fixes.](docs/screenshots/ci-incorrect.png)
![Figure 1f. Green GitHub Actions pr-checks run (#28 on main after merging PR #7): all 14 jobs (tests, UI, eval-image, 10 Docker+Trivy scans, kubeconform) passed in 1m 17s.](docs/screenshots/ci-correct.png)
![Figure 2. Sign-up page (separate from sign-in).](docs/screenshots/ui-01-signup.png)
![Figure 3. Sign-in page.](docs/screenshots/ui-02-signin.png)
![Figure 4. Student profile (skills, hours, weeks, team, compute, goal).](docs/screenshots/ui-03-profile.png)
![Figure 5. Discover run in progress: the live panel shows each backend stage, tool call and the spend against the budget.](docs/screenshots/ui-04-discover.png)
![Figure 6. Discover results, best verdict first (PIVOT before the NO-GO ideas). The run used the offline fallback agents (see section 8).](docs/screenshots/ui-05-discover-results.png)
![Figure 7. Validate: completed run panel (stages, tool calls, cost) above the verdict card. Runs finish in about 2 s, so a mid-run view could not be captured; Figure 5 shows a live Discover run.](docs/screenshots/ui-06-validate-live.png)
![Figure 8. Verdict card: four gates, six scored dimensions with cited evidence, weights, thresholds and sensitivity. Note: the cited cards are off-topic for this idea (known limit, section 8).](docs/screenshots/ui-07-verdict-card.png)
![Figure 9. Challenge: the critic re-checks a claim against its cited quotes. Outcome shown: defended.](docs/screenshots/ui-08-challenge-defended.png)
![Figure 10. Challenge: outcome removed (cited evidence shares no key terms with the claim); a new version is created.](docs/screenshots/ui-08-challenge-removed.png)
![Figure 10b. Challenge: custom unsupported claim removed (overlap 0.17 < 0.50), creating version v3.](docs/screenshots/ui-08-challenge-removed-custom-claim.png)
![Figure 11. What-if applied: a new version exists, and a warning explains that the score did not move because demand pain is driven by evidence (see section 8).](docs/screenshots/ui-09-whatif-v2.png)
![Figure 11b. Compare v5 against v6 after the what-if: delta 0.0 on every dimension, consistent with the toast.](docs/screenshots/ui-09b-whatif-compare.png)
![Figure 12. Verdict INSUFFICIENT_EVIDENCE for a nonsense idea, with the explanation.](docs/screenshots/ui-10-insufficient-evidence.png)
![Figure 13. History and compare.](docs/screenshots/ui-11-history-compare.png)
![Figure 14. System and Ops: service health.](docs/screenshots/ui-12-ops-dashboard.png)
![Figure 15. System and Ops: knowledge base coverage.](docs/screenshots/ui-12b-ops-knowledge-base.png)
![Figure 16. A run trace.](docs/screenshots/ui-13-trace.png)
![Figure 17. AgentOps tab with the drift status panel (status unknown in this run).](docs/screenshots/ui-14-drift.png)
![Figure 18. All pods Ready on Kubernetes (real command output, rendered as an image).](docs/screenshots/k8s-01-pods.png)
![Figure 19. NetworkPolicy test, 10 of 10 checks passed (real command output, rendered).](docs/screenshots/k8s-02-netpolicy.png)
![Figure 20. Rollout and rollback: a broken image never became Ready, old pods kept serving, rollout undo restored the good image (real output, rendered).](docs/screenshots/k8s-03-rollout.png)
![Figure 21. Retrieval result (rendered from eval/results/retrieval_baseline.json).](docs/screenshots/eval-01-retrieval.png)
![Figure 22. Fine-tuning comparison (rendered from eval/results/finetune_comparison.json).](docs/screenshots/eval-02-finetune-comparison.png)
![Figure 23. Verdict tuning before and after (rendered from eval/results/verdict_tuning.json).](docs/screenshots/eval-03-verdict-tuning.png)
![Figure 24. Jenkins build #5 (success): pipeline steps for checkout, build, push, deploy, smoke test and evaluation.](docs/screenshots/jenkins-01-green-build.png)
![Figure 25. Jenkins console: smoke test passed.](docs/screenshots/jenkins-02-green-console-smoke.png)
![Figure 26. Jenkins build #3 (failed): scripts were not executable, `Permission denied` at the build stage. Fixed afterwards.](docs/screenshots/jenkins-03-failed-build.png)
![Figure 26b. Jenkins build #3 Pipeline Steps view showing the failed build stage and skipped downstream stages.](docs/screenshots/jenkins-03-failed-build-steps.png)
![Figure 27. Jenkins build #3 post-failure step: rollback found no previous revision because nothing had been deployed.](docs/screenshots/jenkins-03-failed-rollback.png)

## Appendix B: AI Usage Log
All production code, tests, manifests, and documentation were produced with AI coding assistants (Claude Code and Antigravity) under the authors' direction (`docs/ai-usage-log.md`).

| Date | Tool | What was asked for | What the authors changed / checked | Why |
| --- | --- | --- | --- | --- |
| 2026-12-04 | Antigravity | Architecture plan and module layout (M1–M14) | Grouped M8/M9/M12 into `services/agents` and M6/M6i/M7 into `services/kb` (ADR-003) | Fewer containers for a laptop cluster |
| 2026-12-05 | Antigravity | Shared Pydantic schemas and M11 verdict engine | Checked Section 5.4 worked example against unit tests | Deterministic behaviour as specified |
| 2026-12-05 | Claude Code | Backend hardening (orchestrator SSE/budgets, gateway auth, critic/scorer fallbacks) | Reviewed via unit, integration, and end-to-end runs | Replace first-pass implementations |
| 2026-12-05 | Claude Code | Data/ML: 2,740-card snapshot, retrieval eval, verdict tuning, fine-tuning scripts | 120 test rows later human-reviewed in `review_checklist.csv` | Ground-truth review & offline eval |
| 2026-12-05 | Claude Code | React UI (Discover, Validate, VerdictCard, Challenge, History, Compare, Ops) | Verified with 45 Vitest + 4 Playwright checks | Interactive user interface |
| 2026-12-05 | Claude Code | Platform (Dockerfiles, Compose, K8s, GitHub Actions, Jenkinsfile, docs) | Verified on Docker Desktop K8s, local Jenkins, and GitHub Actions | Reproducible deployment & CI/CD |

## Appendix C: Design Decision Records (ADRs)
Full records are in `docs/decisions/001-004`.

- **ADR-001 (Hybrid Search + Reranker, M6)**: Accepted. Combines BM25 + dense vectors via RRF (`k = 60`) and lexical reranking (`KB_RERANK=cross-encoder` optional). Measured **Recall@5 = 0.90, MRR@5 = 0.8111** on 2,740 cards / 30 queries (`hashed-bow-256`).
- **ADR-002 (Deterministic Verdict Engine, M11)**: Accepted. Zero LLM calls in `services/verdict`; enforces 4 hard gates, goal-weighted scoring, `T_go`/`T_no`/`floor` thresholds, confidence abstention, `+/-20%` weight & `+/-1` score sensitivity, and what-if search.
- **ADR-003 (Modular 9-Service + UI Layout)**: Accepted. Groups M8/M9/M12 into `services/agents` and M6/M6i/M7 into `services/kb` (10 total images) so laptop K8s stays lightweight while keeping M5 internet egress isolation and M11 determinism enforceable per pod.
- **ADR-004 (Async Runs, SSE & Durable State, M3)**: Accepted. `POST /validate` returns `run_id` immediately; `GET /runs/{id}/events` streams sequenced SSE with `Last-Event-ID` replay; run state persists in Redis / `STATE_DIR` PVC for pod-restart recovery.

## Appendix D: Team Contribution & Sign-Off Table

| Metric / Area | Abdul Mannan (`i24-3038`, `MannanJaffery`) | Zain Sheraz (`i24-3115`, `zain10sheraz`) |
| --- | --- | --- |
| Total commits across all branches | **83 commits** | **73 commits** |
| Primary areas | Architecture, UI overhaul (`feature/ui-update`), fine-tuning & human review (`feature/human-review-labels`), Verdict & Orchestrator, Report & K8s/Jenkins verification | Gateway observability (`feature/gateway-observability`), backend hardening (`feature/backend-hardening`), CI/CD & Trivy fixes, PR reviews & merges (`main`) |
| Signature | _______________________ | _______________________ |
