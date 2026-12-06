# Known limits and honest status

What is **not** done or **not** verified, so nobody reads more into the repository than it supports.

## Data and models
- **LoRA evaluation: base and fine-tuned measured, hosted not.** QLoRA fine-tuning of Qwen2.5-1.5B-Instruct ran on a
  Colab T4 (124 Groq-drafted rows, 3 epochs, 24 steps, 141 s, logged loss 0.98 at step 5 to 0.45 at step 20, mean training loss 0.65; `jobs/finetune/train_run.json`).
  The evaluation ran on a Kaggle T4 over 33 test rows (9 ideas); labels are Groq drafts, not human-checked. Results
  (`eval/results/finetune_comparison.json`): base MAE 1.86, within-1 33%, valid JSON 97%, real evidence ids 30%;
  fine-tuned MAE 1.80, within-1 39%, valid JSON 100%, real evidence ids 100%; latency 4.5 s vs 5.5 s. The gain is in
  format and evidence grounding; the score error improvement (1.86 -> 1.80) is within noise at this sample size.
  The hosted column (Groq `openai/gpt-oss-120b`) **failed twice and has no score**: a 33-row run stalled on HTTP 429
  (free-tier rate limit; a second API key did not help, which suggests the limit is per account or per day), and a
  retry on the first 10 test rows (15 s spacing, up to 4 retries per call) still returned 429 on 5 of 10 calls. The
  harness reports no metric when more than 20% of calls error, so none is given
  (`eval/results/groq_evaluation_result.json`; full write-up and table: `docs/finetune-evaluation.md`). A hosted score needs a day with free quota, a paid tier, or another
  provider; it was not estimated. One failure case is recorded
  (`idea_042`, risk: predicted 1, label 5). No fine-tuned model is deployed: the scorer uses `heuristic-baseline@v1`
  with a Groq fallback. The adapter is kept out of git (`models/`).
- **Human labels are pending.** `eval/labelled_set.json` holds 36 AI-drafted `proposed_verdict` labels; `human_verified`
  is 0. Verdict-tuning results are against those proposals, and no threshold was changed because of them.
- **Reddit was not collected** (robots.txt disallow and no OAuth credentials). The snapshot covers GitHub, Hacker News,
  Product Hunt and Y Combinator (2,740 cards, `data/snapshots/manifest.json`).
- **Real embeddings are blocked:** `fastembed` could not download `BAAI/bge-small-en-v1.5` in the build environment;
  all retrieval numbers (Recall@5 0.90, MRR@5 0.8111) use the hashed bag-of-words embedder. Cross-encoder reranking was not measured.
- Labels for the LLM-judge style checks and the Groq-drafted data depend on a `GROQ_API_KEY` that is not committed.

## Infrastructure
- Qdrant is exercised by the compose stack (`QDRANT_URL=http://qdrant:6333`); Postgres is used by the gateway in compose.
  The KB itself uses SQLite on a volume (it supports `KB_DATABASE_URL` for Postgres; that path was **not** tested).
- The orchestrator is single-replica (ReadWriteOnce volume, local run state).
- The gateway runs `alembic upgrade head` at start-up; with several replicas starting simultaneously the migration is
  not serialised (Alembic takes no advisory lock). Roll out one replica first for schema changes.
- NetworkPolicy enforcement depends on the CNI. `scripts/k8s_netpolicy_test.sh` reports whether policies are enforced;
  see the README "Verification status" for the result on the cluster that was available.
- **Jenkins ran locally in Docker and the pipeline passed** (build #4 without and #5 with the evaluation, stages checkout,
  build and tag, push, deploy, smoke test, evaluation; retrieval recall@5 0.9 in the evaluation stage). Running it found
  and fixed three bugs: the pinned Jenkins base image was too old for current plugins, the Debian `docker.io` package
  has no CLI (now `docker-cli`), and the scripts were stored as mode 100644 so `./scripts/...` failed with "Permission
  denied" (build #3; scripts are now mode 100755 and the Jenkinsfile calls them with `bash`). Caveats: the job built a
  scratch git copy of the repository (served by `git daemon` inside the container because Jenkins refused `file://`
  checkouts), the cluster was reached by attaching the Jenkins container to the cluster's Docker network and using the
  node IP (`kubernetes.docker.internal` was refused), and the rollback path was **not exercised for real**: in the
  failed build #3 `kubectl rollout undo` found no previous revision because nothing had been deployed yet. The nightly
  timer trigger was not exercised. A GitHub webhook cannot reach a laptop, so SCM polling would be needed. GitHub Actions
  workflows were validated locally (commands reproduced in a clean virtualenv) but not executed on GitHub.
- Image scanning (Trivy) was not run locally.
- Resource requests/limits come from a single idle-ish `docker stats` snapshot plus one end-to-end run, not a load test
  (`k8s/RESOURCES.md`).

## Product
- Verdicts rest on a small, public-web evidence base (2,740 cards) and heuristic estimators; they are decision support
  for a student project, not market research.
- The UI e2e tests run against a bundled mock API; the real stack was exercised through the HTTP API flow, not
  through a browser, in the platform verification.

## Observed in the screenshot run (Kubernetes, offline fallback agents)
- **The evidence gate is lenient for niche ideas.** It counts retrieved cards that share at least 3 key terms with the
  idea text (`EVIDENCE_MIN_SHARED`). A long idea description can share three generic words ("browser", "based", "tool")
  with an unrelated card. Observed on the Kubernetes cluster: the idea "Local-first Kubernetes NetworkPolicy visualizer"
  retrieved cards about a browser voice-chat app, the scorer reported "0 effective sources ... keyword overlap 0.07", yet
  the Evidence gate showed Pass and the verdict was PIVOT 56.5. Nonsense ideas are caught (INSUFFICIENT_EVIDENCE), but
  a real idea outside the 2,740-card corpus can get a verdict built on off-topic evidence. A stricter relevance rule
  (a share of the idea's terms, or real embeddings) is the fix; it was not changed or measured.
- **What-if on evidence-driven dimensions does not move the score.** Applying "raise demand_pain from 1.0 to 3.5"
  creates version 2 but the re-score keeps the evidence-derived 1.0 (delta 0.0 on every dimension), because those
  dimensions only change with new evidence. A what-if that changes a non-evidence dimension (for example scope or
  hours for feasibility) can move the verdict.
- **The Kubernetes demo run used the offline fallback agents** ("Ideator Offline", heuristic scorers, $0.0000 spend,
  LLM cache 0 hits). The Groq key was present in the cluster secret, but the free tier was rate-limited (HTTP 429, see
  `docs/finetune-evaluation.md`), so the screenshots show fallback behaviour, not live-model output. Discover titles
  and texts in that mode are truncated scraped snippets.
- **Cache hits were 0 in the demo runs**; the identical-idea cache path was not re-tested after the screenshots.

## Verified on a real cluster (Docker Desktop Kubernetes, kindnet CNI)
- All 14 pods Ready from `k8s/`; the real Validate flow ran through the UI's `/api` proxy and the in-cluster KB.
- `scripts/k8s_netpolicy_test.sh`: 10/10 checks (only tool-layer reaches the internet; the UI reaches only the gateway).
- `scripts/k8s_rollout_demo.sh`: a broken image never became Ready, old pods kept serving, `rollout undo` restored it.
- The same flow ran on the Docker Compose stack with real Postgres (migrations), Redis and Qdrant. That run found and
  fixed a Postgres-only foreign-key ordering bug in registration.
