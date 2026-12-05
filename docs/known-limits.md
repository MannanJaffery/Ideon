# Known limits and honest status

What is **not** done or **not** verified, so nobody reads more into the repository than it supports.

## Data and models
- **LoRA training ran; its evaluation is still pending.** QLoRA fine-tuning of Qwen2.5-1.5B-Instruct ran on a Colab T4
  (124 Groq-drafted rows, 3 epochs, 24 steps, 141 s, training loss 0.98 -> 0.45; record in `jobs/finetune/train_run.json`).
  The first evaluation in that run was **invalid**: every generation raised and the old harness reported the zeros as
  results. The harness is fixed (errors are recorded and a run with more than 20% errors is `failed`), and
  `eval/results/finetune_comparison.json` says `not_measured` until `notebooks/colab_eval_only.ipynb` is re-run. No
  fine-tuned model is deployed: the scorer uses `heuristic-baseline@v1` with a Groq fallback. The adapter is kept out
  of git (`models/`), and the training labels are Groq drafts, not human-checked.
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
- Jenkins was **not run** (no Jenkins instance); the Jenkinsfile and `jenkins/` helper are untested beyond review. GitHub Actions workflows were validated locally (commands reproduced in a clean virtualenv) but
  not executed on GitHub.
- Image scanning (Trivy) was not run locally.
- Resource requests/limits come from a single idle-ish `docker stats` snapshot plus one end-to-end run, not a load test
  (`k8s/RESOURCES.md`).

## Product
- Verdicts rest on a small, public-web evidence base (2,740 cards) and heuristic estimators; they are decision support
  for a student project, not market research.
- The UI e2e tests run against a bundled mock API; the real stack was exercised through the HTTP API flow, not
  through a browser, in the platform verification.

## Verified on a real cluster (Docker Desktop Kubernetes, kindnet CNI)
- All 14 pods Ready from `k8s/`; the real Validate flow ran through the UI's `/api` proxy and the in-cluster KB.
- `scripts/k8s_netpolicy_test.sh`: 10/10 checks (only tool-layer reaches the internet; the UI reaches only the gateway).
- `scripts/k8s_rollout_demo.sh`: a broken image never became Ready, old pods kept serving, `rollout undo` restored it.
- The same flow ran on the Docker Compose stack with real Postgres (migrations), Redis and Qdrant. That run found and
  fixed a Postgres-only foreign-key ordering bug in registration.
