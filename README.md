# Ideon: Idea Generator with Go / No-Go

A multi-agent system that helps a student pick a project. A student saves a profile (skills, hours, team, compute,
goal) and then either **Discovers** ideas generated from gaps in a knowledge base of public startup data, or
**Validates** their own idea. Every idea gets a verdict (`GO`, `PIVOT`, `NO-GO`, `INSUFFICIENT_EVIDENCE`) with the
evidence behind it, what would change it, and how stable it is.

**Principle:** models only produce evidence-cited scores. A deterministic, unit-tested engine (M11, no LLM) turns the
six scores into the verdict, so the same input always gives the same output. This is decision support, not a
prediction of success. See `docs/known-limits.md` for what is and is not verified.

## Modules

| Module | Folder | What it does |
| --- | --- | --- |
| M1 Web UI | `services/ui` | React + TypeScript, light theme, sign-in / sign-up, live run panel, verdict card |
| M1/M2 Gateway | `services/gateway` | Only public entrance: JWT auth, profile, runs (SSE), history, compare, Alembic migrations, versioned Redis cache, rate limits |
| M3 Orchestrator | `services/orchestrator` | Discover/Validate state machines, durable state, retries, budgets, approvals, clarifying questions |
| M4 Scouts | `services/scouts` | Hacker News, GitHub, Product Hunt, YC connectors; CronJob + on demand |
| M5 Tool layer | `services/tool-layer` | The single internet exit: allow-list, rate limits, robots.txt, cache, injection sanitiser |
| M6/M6i/M7 Knowledge base | `services/kb` | Persistent cards, hybrid BM25 + vector search with fusion and reranking, ingestion, niche clustering and trends |
| M8/M9/M12 Agents | `services/agents` | Ideator / Gap Analyst / Skeptic debate, parallel scorers, hours estimator, critic and input rails |
| M10 Scorer | `services/scorer` | `/score`: fine-tuned model when `SCORER_MODEL_PATH` is set, otherwise the honest `heuristic-baseline@v1`; Groq fallback |
| M10t Fine-tuning | `jobs/finetune`, `notebooks` | Dataset builder, QLoRA training notebook, three-way evaluation |
| M11 Verdict engine | `services/verdict` | Four hard gates, weighted score, confidence, sensitivity, what-if |
| M13 AgenticOps | `services/agentops` | Traces, budgets, prompt/rubric registry, drift reports, replay, dashboard, `/metrics` |
| M14 Platform | `k8s`, `.github`, `Jenkinsfile`, `jenkins`, `scripts` | Images, manifests, NetworkPolicy, CI, delivery |

Shared schemas: `schemas/` (Pydantic + exported JSON Schema). Rubrics: `rubrics/`. Prompts: `prompts/`. Evaluation: `eval/`.
Public API contract: `docs/api-contract.md`. Decisions: `docs/decisions/`.

## Run it

### 1. Docker Compose (recommended)

```bash
cp .env.example .env            # optional: add GROQ_API_KEY (and GITHUB_TOKEN); everything also runs without keys
docker compose up -d --build    # UI http://localhost:3000, API http://localhost:8000
PYTHONPATH=".;schemas" python -m jobs.ingest.bulk_ingest --restore data/snapshots/cards.jsonl --kb-url http://localhost:8003
```

The last command loads the committed 2,740-card snapshot (Hacker News, GitHub, Product Hunt, YC) into the KB.
Every host port can be remapped (for example `GATEWAY_PORT=18000 UI_PORT=13000`). Stop with `docker compose down`.

### 2. Local processes (development)

```bash
pip install -r requirements-dev.txt ./schemas
(cd services/ui && npm ci)
powershell -ExecutionPolicy Bypass -File scripts/start_local.ps1      # services on 8000-8008, UI on 5173
```

### 3. Kubernetes (namespace `idea-validator`)

```bash
scripts/build_images.sh                                   # tags images by commit SHA (default tag: dev)
kubectl apply -f k8s/00-namespace.yaml
GROQ_API_KEY=... scripts/k8s_create_secrets.sh            # generates random secrets; never committed
kubectl apply -f k8s/                                     # sub-folders (secrets template, eval Job) are not applied
kubectl -n idea-validator get pods
kubectl -n idea-validator port-forward svc/ui 3000:8080   # UI (and /api proxy)
scripts/k8s_netpolicy_test.sh                             # NetworkPolicy checks (needs a CNI that enforces them)
scripts/k8s_rollout_demo.sh                               # bad rollout -> kubectl rollout undo
```

Verdict thresholds live in the `verdict-config` ConfigMap (`k8s/10-config.yaml`). The evaluation Job is
`k8s/jobs/eval-job.yaml` (run by Jenkins nightly or `scripts/check_eval.sh`).

### 4. Fine-tuning on Colab

```bash
python scripts/make_colab_bundle.py      # writes ideon_colab_bundle.zip
```

Open `notebooks/colab_run_all.ipynb` in Colab (T4 GPU), run all, upload the bundle when asked, and download
`ideon_results.zip`. Label quality and measured numbers are written to `eval/results/finetune_comparison.json`.

## Checks

```bash
ruff check schemas services jobs eval scripts --exclude notebooks
mypy schemas/ideon_schemas jobs eval services/verdict/src services/gateway/src services/scouts/src services/kb/src \
     services/scorer/src services/agents/src services/orchestrator/src services/agentops/src
pytest schemas/tests services jobs eval -q
python scripts/eval_gate.py                       # retrieval + verdict regression gate
(cd services/ui && npm test -- --run && npm run build)
(cd services/ui && npm run e2e)                   # UI against the bundled mock API
(cd services/ui && npm run e2e:live)              # UI against a running real stack
```

## Configuration

Settings are environment variables or ConfigMaps; `.env.example` lists every name with no secrets.

| Variable | Used by | Meaning |
| --- | --- | --- |
| `GROQ_API_KEY`, `GROQ_MODEL` | agents, scorer | Hosted model (default `openai/gpt-oss-120b`); without a key every agent uses a clearly labelled offline fallback |
| `JWT_SECRET`, `INTERNAL_TOKEN` | gateway, orchestrator | Auth signing and service-to-service token |
| `DATABASE_URL`, `REDIS_URL` | gateway | Postgres (SQLite by default locally) and cache |
| `QDRANT_URL`, `KB_DATA_DIR`, `KB_DATABASE_URL`, `KB_EMBEDDER`, `KB_RERANK` | kb | Vector store, data volume, embedder and reranker |
| `T_GO`, `T_NO`, `FLOOR`, `MIN_CONFIDENCE` | verdict | Verdict rules |
| `MAX_COST_USD_PER_RUN`, `MAX_TOKENS_PER_RUN`, `MAX_PAGES_PER_RUN`, `MAX_STEPS_PER_RUN` | orchestrator | Run budgets; above them the user is asked to approve |
| `GITHUB_TOKEN`, `PRODUCT_HUNT_TOKEN`, `REDDIT_CLIENT_ID/SECRET` | scouts | Optional API keys |

## Data and ethics

Official APIs only (Hacker News Firebase/Algolia, GitHub REST, Product Hunt, YC public pages) through the tool layer,
which enforces the allow-list, per-domain rate limits and robots.txt. Cards keep only a name, public text and URL, and
every verdict links its evidence to the source. Fetched text is data: instructions inside it are stripped. Reddit was
not collected (its robots.txt disallows it and no OAuth keys were available).

## Status

See `docs/known-limits.md` for the verified-versus-not list, `docs/report-outline.md` for the report mapping and
`docs/screenshot-checklist.md` for the submission screenshots.
