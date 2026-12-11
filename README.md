<div align="center">

# Ideon

### A multi-agent decision-support platform that tells a student whether a project idea is a **GO**, a **PIVOT** or a **NO-GO**, with the evidence to back it up.

[![pr-checks](https://github.com/MannanJaffery/Ideon/actions/workflows/pr-checks.yml/badge.svg)](https://github.com/MannanJaffery/Ideon/actions/workflows/pr-checks.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-9_services-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-18_+_TypeScript-61DAFB?logo=react&logoColor=black)
![Docker](https://img.shields.io/badge/Docker-10_images-2496ED?logo=docker&logoColor=white)
![Kubernetes](https://img.shields.io/badge/Kubernetes-13_workloads-326CE5?logo=kubernetes&logoColor=white)
![Jenkins](https://img.shields.io/badge/Jenkins-CD_pipeline-D24939?logo=jenkins&logoColor=white)
![Trivy](https://img.shields.io/badge/Trivy-image_scanning-1904DA?logo=aqua&logoColor=white)

<img src="docs/screenshots/readme/validate-verdict-card.png" alt="Ideon verdict card: PIVOT 56.5, four hard gates, six dimension scores with cited evidence" width="860">

<sub>A real verdict card from the Kubernetes deployment: hard gates, six dimension scores, evidence chips linking to sources, weights, thresholds and a sensitivity check.</sub>

</div>

---

## Contents

[What it does](#what-it-does) · [Architecture](#architecture) · [Services](#services) · [Request lifecycle](#request-lifecycle) · [Verdict engine](#verdict-engine) · [Docker](#docker) · [Kubernetes](#kubernetes) · [CI/CD](#cicd) · [Evaluation gates](#evaluation-and-regression-gates) · [Observability](#observability-agentops) · [Security](#security-and-safety) · [Product tour](#product-tour) · [Run it](#run-it) · [Repository layout](#repository-layout) · [Limitations](#limitations)

---

## What it does

A student saves a profile (skills, hours per week, team, compute, goal). Ideon then either **Discovers** ideas by finding gaps in a knowledge base of public startup data, or **Validates** an idea the student already has. Every idea ends with one of four verdicts (`GO`, `PIVOT`, `NO-GO`, `INSUFFICIENT_EVIDENCE`), the evidence behind it, what would change it, and how stable it is.

> **Design principle:** models only produce *evidence-cited scores*. A deterministic, unit-tested engine with **no LLM in it** turns those scores into the verdict, so the same input always gives the same output. This is decision support, not a prediction of success.

This repository is mostly a **systems project**: the interesting part is how fourteen modules are split into services, connected, deployed, secured, observed and regression-tested. The sections below follow that order.

## Architecture

Nine Python services and one React app, each with its own Dockerfile, deployed as 13 workloads (14 pods) in a single Kubernetes namespace. The boundaries are real: internet access exists in exactly one service, the verdict engine cannot call a model, and a run survives a pod restart.

```mermaid
flowchart LR
    user(["Student<br/>browser"])

    subgraph edgeLayer["Edge"]
        ing["Ingress<br/>ideon.local"]
        ui["<b>UI</b><br/>React + TypeScript<br/>nginx :8080"]
    end

    subgraph control["Control plane"]
        gw["<b>Gateway</b> :8000<br/>JWT auth · SSE · rate limits<br/>versioned cache · Alembic<br/>HPA 2 to 5 replicas"]
        orch["<b>Orchestrator</b> :8001<br/>Discover and Validate<br/>durable state · retries<br/>budgets · approvals"]
    end

    subgraph intel["Reasoning and decision"]
        agents["<b>Agents</b> :8004<br/>Ideator · Gap analyst · Skeptic<br/>6 scorers · Critic · rails"]
        scorer["<b>Scorer</b> :8005<br/>fine-tuned model or<br/>heuristic baseline"]
        verdict["<b>Verdict engine</b> :8006<br/>deterministic · no LLM<br/>4 hard gates · sensitivity"]
        agentops["<b>AgentOps</b> :8007<br/>traces · budgets · drift<br/>prompt and rubric registry"]
    end

    subgraph evidence["Evidence pipeline"]
        scouts["<b>Scouts</b> :8008<br/>HN · GitHub · Product Hunt · YC<br/>CronJobs + on demand"]
        tool["<b>Tool layer</b> :8002<br/>the only internet exit<br/>allow-list · robots.txt · sanitiser"]
        kb["<b>Knowledge base</b> :8003<br/>hybrid BM25 + vector<br/>fusion · rerank · niches"]
    end

    subgraph stateLayer["State"]
        pg[("PostgreSQL<br/>users · ideas · versions")]
        redis[("Redis<br/>cache · run state")]
        qd[("Qdrant<br/>vectors")]
        pvc[("PVCs<br/>KB · traces · run state")]
    end

    subgraph ext["External"]
        web["Public sources<br/>HN · GitHub · PH · YC"]
        llm["Hosted LLM<br/>Groq"]
    end

    user --> ing --> ui -->|"/api"| gw
    gw --> orch
    gw --- pg
    gw --- redis
    orch --> scouts
    orch --> kb
    orch --> agents
    orch --> verdict
    orch --> agentops
    orch --- redis
    orch --- pvc
    agents --> scorer
    agents --> kb
    scouts --> tool
    scouts -->|"cards"| kb
    kb --- qd
    kb --- pvc
    agentops --- pvc
    tool ==>|"only egress"| web
    agents -.->|"fallback"| llm
    scorer -.->|"fallback"| llm

    classDef svc fill:#eef2ff,stroke:#4f46e5,color:#1e1b4b;
    classDef det fill:#ecfdf5,stroke:#059669,color:#064e3b;
    classDef store fill:#fff7ed,stroke:#ea580c,color:#7c2d12;
    classDef out fill:#f1f5f9,stroke:#64748b,color:#0f172a;
    class ui,gw,orch,agents,scorer,agentops,scouts,tool,kb svc;
    class verdict det;
    class pg,redis,qd,pvc store;
    class web,llm,user,ing out;
```

**Decisions that shape the system** (full write-ups in [`docs/decisions/`](docs/decisions)):

| Decision | What it buys | ADR |
| --- | --- | --- |
| Modules grouped into nine services, not fourteen | Enforceable boundaries (egress, determinism) without a pod per module on a laptop cluster | [003](docs/decisions/003-modular-backend.md) |
| Deterministic verdict engine, LLMs only score | Reproducible verdicts, hard gates that cannot be talked around, unit-testable rules | [002](docs/decisions/002-deterministic-verdict.md) |
| Async runs, Server-Sent Events, durable run state | Minutes-long runs that stream progress, pause for questions or approvals, and resume after a restart | [004](docs/decisions/004-async-runs-sse-durable-state.md) |
| Hybrid retrieval (BM25 + vectors, fused and reranked) | Better recall than either alone, measured against a stored baseline | [001](docs/decisions/001-hybrid-rag.md) |
| One internet exit (the tool layer) | Allow-list, robots.txt, rate limits and prompt-injection stripping in one place, enforced by NetworkPolicy | see [Kubernetes](#kubernetes) |

## Services

| Service | Port | Stack | Responsibility |
| --- | --- | --- | --- |
| **ui** | 8080 | React 18, TypeScript, Vite, Tailwind, TanStack Query, Recharts, nginx | Discover, Validate, History, Compare, System & Ops. nginx serves the SPA and proxies `/api` to the gateway with SSE-safe buffering settings |
| **gateway** | 8000 | FastAPI, SQLAlchemy, Alembic, PyJWT | The only public API: auth, profile, runs, SSE, history, compare. Versioned Redis cache, rate limits, Prometheus-style `/metrics`. Migrations on start-up |
| **orchestrator** | 8001 | FastAPI, Redis | Discover and Validate state machines, durable per-step state, retries, budgets, clarifying questions, approvals, crash recovery |
| **tool-layer** | 8002 | FastAPI | The single internet exit: domain allow-list, per-domain rate limits, robots.txt, response cache, injection sanitiser |
| **kb** | 8003 | FastAPI, Qdrant, SQLAlchemy, scikit-learn | Persistent evidence cards, hybrid BM25 + vector search, fusion, reranking, ingestion, niche clustering and trends |
| **agents** | 8004 | FastAPI | Ideator, Gap Analyst, Skeptic debate; six dimension scorers; hours estimator; critic; input and output rails |
| **scorer** | 8005 | FastAPI | `/score`: a fine-tuned model when `SCORER_MODEL_PATH` is set, otherwise the labelled `heuristic-baseline@v1`, with a hosted-model fallback |
| **verdict** | 8006 | FastAPI (pure Python rules) | Four hard gates, weighted score, thresholds, confidence, sensitivity analysis, what-if search |
| **agentops** | 8007 | FastAPI | Traces, cost and latency, budgets, prompt and rubric registry, drift reports, replay |
| **scouts** | 8008 | FastAPI | Hacker News, GitHub, Product Hunt and YC connectors, run as CronJobs and on demand |

Shared contracts live in [`schemas/`](schemas) (Pydantic models plus exported JSON Schema); rubrics in [`rubrics/`](rubrics); versioned prompts in [`prompts/`](prompts); the public API in [`docs/api-contract.md`](docs/api-contract.md).

## Request lifecycle

What happens between pressing **Validate** and seeing a verdict. The browser never waits on one long request: the gateway answers with a `run_id` straight away and the UI follows a Server-Sent Events stream, so a run can take minutes, pause for a question or a cost approval, and resume after the orchestrator pod is restarted.

```mermaid
sequenceDiagram
    autonumber
    actor S as Student
    participant UI as UI
    participant GW as Gateway
    participant OR as Orchestrator
    participant KB as Knowledge base
    participant AG as Agents + Scorer
    participant VE as Verdict engine
    participant AO as AgentOps
    participant DB as Postgres / Redis

    S->>UI: Submit idea
    UI->>GW: POST /validate (JWT)
    GW->>DB: Cache lookup (idea + profile + versions)
    alt cache hit
        GW-->>UI: completed run + verdict
    else cache miss
        GW->>OR: start run
        GW-->>UI: run_id (immediately)
        UI->>GW: GET /runs/id/events (SSE)
        OR->>KB: retrieve evidence (BM25 + vector, rerank)
        OR->>AG: estimate hours, risk, duplicate
        AG->>AG: six scorers, each cites evidence ids
        AG->>AG: critic checks every claim against its source
        OR->>VE: scores + evidence counts + profile
        VE->>VE: 4 hard gates, weighted score, sensitivity
        VE-->>OR: GO / PIVOT / NO-GO / INSUFFICIENT_EVIDENCE
        OR->>AO: trace, cost, latency, drift inputs
        OR-->>GW: result
        GW->>DB: persist idea version + verdict
        GW-->>UI: SSE events stream live, then done
    end
    opt budget exceeded or ambiguity
        OR-->>UI: waiting_approval / waiting_clarification
        S->>UI: approve or answer
        UI->>GW: POST /runs/id/approve or /answer
    end
```

## Verdict engine

The engine is a pure function over scores, evidence counts and the student's profile. Thresholds and gate limits are read from the `verdict-config` ConfigMap, so they can be changed without rebuilding an image, and the engine, rubric, weight and prompt versions are stamped on every verdict and into cache keys.

```mermaid
flowchart TD
    inp["Six dimension scores 0 to 5<br/>each with evidence ids and confidence<br/><i>Demand · Competition · Differentiation<br/>Feasibility · Risk · Learning</i>"]
    ctx["Student profile<br/>hours · team · compute · goal"]

    inp --> g
    ctx --> g

    subgraph g["Hard gates evaluated first"]
        direction LR
        g1["Evidence<br/>3+ sources on 2+ platforms"]
        g2["Feasibility<br/>estimate within available hours"]
        g3["Risk<br/>no legal or safety blocker"]
        g4["Duplicate<br/>not a near-copy"]
    end

    g -->|"evidence gate fails"| ie(["INSUFFICIENT_EVIDENCE"])
    g -->|"any other gate fails"| ng1(["NO-GO"])
    g -->|"all pass"| w["Weighted score 0 to 100<br/>weights from goal and profile"]
    w --> t{"Thresholds<br/>T_go 70 · T_no 50<br/>floor 1.5 on the first five dimensions"}
    t -->|"70 or more and no dimension under the floor"| go(["GO"])
    t -->|"50 to 70"| pv(["PIVOT"])
    t -->|"below 50"| ng2(["NO-GO"])
    go --> s["Sensitivity check · 14 perturbations<br/>each weight ±20% and least-confident score ±1<br/>any label flip → BORDERLINE, none → STABLE"]
    pv --> s
    ng2 --> s
    s --> out["Verdict + evidence + what would change it<br/>engine, rubric, weight and prompt versions stamped"]

    classDef good fill:#ecfdf5,stroke:#059669,color:#064e3b;
    classDef mid fill:#fffbeb,stroke:#d97706,color:#78350f;
    classDef bad fill:#fef2f2,stroke:#dc2626,color:#7f1d1d;
    classDef neutral fill:#f1f5f9,stroke:#64748b,color:#0f172a;
    class go good;
    class pv mid;
    class ng1,ng2 bad;
    class ie neutral;
```

## Docker

- **Ten images**, one Dockerfile per deployable unit. Python services use multi-stage builds on `python:3.12-slim-bookworm`; the UI builds with Node 22 and ships on `nginx-unprivileged`.
- **Non-root everywhere**: Python services run as uid `10001` and the nginx UI as uid `101`; every image declares a `HEALTHCHECK`.
- **Images are tagged by commit SHA** (`scripts/build_images.sh`), never by a floating tag in the pipeline. A dirty working tree gets a `-dirty` suffix so an unreviewed build cannot be mistaken for a commit.
- **Compose stack for local use** ([`docker-compose.yml`](docker-compose.yml)): Postgres 16, Redis 7, Qdrant plus all ten services, health-gated start order (`depends_on: condition: service_healthy`), named volumes for every piece of state, and every host port bound to `127.0.0.1` and overridable.
- **A separate evaluation image** (`eval/Dockerfile`) runs the regression gate the same way in CI, in Jenkins and as a Kubernetes Job.

## Kubernetes

Everything under [`k8s/`](k8s) is applied with `kubectl apply -f k8s/`, in the `idea-validator` namespace.

```mermaid
flowchart TB
    client(["Client"]) --> ing["Ingress<br/>ideon.local → ui:8080"]

    subgraph ns["Namespace idea-validator · default-deny NetworkPolicy"]
        direction TB

        subgraph stateless["Deployments · RollingUpdate maxUnavailable 0 · non-root uid 10001 · seccomp · drop ALL"]
            direction LR
            ui["ui"]
            gw["gateway x2<br/>HPA 2 to 5 at 70% CPU"]
            orch["orchestrator"]
            kb["kb"]
            ag["agents"]
            sc["scorer"]
            ve["verdict"]
            ao["agentops"]
            sco["scouts"]
            tl["tool-layer"]
            rd["redis"]
        end

        subgraph stateful["StatefulSets"]
            direction LR
            pg[("postgres-0<br/>pg-data PVC 2Gi")]
            qd[("qdrant-0<br/>qdrant-data PVC 2Gi")]
        end

        subgraph pvcs["PersistentVolumeClaims"]
            direction LR
            p1[("kb-data 2Gi")]
            p2[("agentops-traces 1Gi")]
            p3[("orchestrator-state 1Gi")]
        end

        subgraph batch["CronJobs · concurrencyPolicy Forbid"]
            direction LR
            c1["scout-hn<br/>every 6 h"]
            c2["scout-github-yc<br/>every 12 h"]
            ev["ideon-eval Job<br/>nightly from Jenkins"]
        end

        cfg["ConfigMaps<br/>ideon-config · verdict-config<br/>thresholds changeable without a rebuild"]
        sec["Secret ideon-secrets<br/>generated at deploy, never committed"]
    end

    ing --> ui
    ui --> gw
    gw --> pg
    kb --> qd
    kb --- p1
    ao --- p2
    orch --- p3
    c1 --> sco
    c2 --> sco
    cfg -.-> stateless
    sec -.-> stateless
    tl ==>|"only pod allowed public egress"| net(["Internet"])

    classDef w fill:#eef2ff,stroke:#4f46e5,color:#1e1b4b;
    classDef s fill:#fff7ed,stroke:#ea580c,color:#7c2d12;
    classDef b fill:#f0fdf4,stroke:#16a34a,color:#14532d;
    class ui,gw,orch,kb,ag,sc,ve,ao,sco,tl,rd w;
    class pg,qd,p1,p2,p3 s;
    class c1,c2,ev b;
```

| Concern | How it is done | Manifest |
| --- | --- | --- |
| **Rollouts** | `RollingUpdate` with `maxUnavailable: 0, maxSurge: 1`; a bad image never becomes Ready, so the old pods keep serving | [`30-services.yaml`](k8s/30-services.yaml) |
| **Health** | Readiness (`/ready`) and liveness (`/health`) probes on every service | [`30-services.yaml`](k8s/30-services.yaml) |
| **Scaling** | HorizontalPodAutoscaler on the gateway, 2 to 5 replicas at 70% CPU | [`40-ingress-hpa.yaml`](k8s/40-ingress-hpa.yaml) |
| **State** | Postgres and Qdrant as StatefulSets with volume claim templates; PVCs for KB data, traces and run state | [`20-data.yaml`](k8s/20-data.yaml) |
| **Scheduled work** | CronJobs for the scouts (every 6 h and 12 h), `concurrencyPolicy: Forbid`, bounded job history | [`50-cronjobs.yaml`](k8s/50-cronjobs.yaml) |
| **Config** | ConfigMaps for endpoints, budgets and verdict thresholds; one Secret generated at deploy time and never committed | [`10-config.yaml`](k8s/10-config.yaml), [`secrets/`](k8s/secrets) |
| **Ingress** | One rule to the UI, which proxies `/api` to the gateway | [`40-ingress-hpa.yaml`](k8s/40-ingress-hpa.yaml) |
| **Pod hardening** | `runAsNonRoot` (uid 10001, UI 101), `seccompProfile: RuntimeDefault`, `allowPrivilegeEscalation: false`, all capabilities dropped | [`30-services.yaml`](k8s/30-services.yaml) |
| **Resources** | Requests and limits on every workload, with the measured memory next to them | [`RESOURCES.md`](k8s/RESOURCES.md) |
| **Evaluation** | The regression gate runs as a Kubernetes Job | [`jobs/eval-job.yaml`](k8s/jobs/eval-job.yaml) |

### Network isolation

The namespace starts from **default deny** for ingress and egress, then opens only what is needed. The one rule that matters most: **only the tool layer can reach the public internet**, and only on 80/443 to public addresses (private ranges and link-local are excluded). The UI can reach the gateway and nothing else.

```mermaid
flowchart LR
    ic["Ingress controller"] -->|"8080"| ui["ui"]
    ui -->|"8000 only"| gw["gateway"]
    gw --> svc["orchestrator · kb · verdict<br/>agents · scorer · agentops · scouts"]
    svc <--> svc
    scouts["scouts"] -->|"8002"| tl["tool-layer"]
    tl ==>|"80 / 443 · public IPs only<br/>RFC1918 + link-local blocked"| net(["Public internet"])
    ag["agents · scorer"] -.->|"443 · hosted LLM"| net
    dns["kube-dns"]

    ui -. "denied" .-> net
    gw -. "denied" .-> net
    ui -. "denied" .-> svc

    classDef ok fill:#ecfdf5,stroke:#059669,color:#064e3b;
    classDef out fill:#f1f5f9,stroke:#64748b,color:#0f172a;
    class ui,gw,svc,scouts,tl,ag,dns ok;
    class net,ic out;
```

<table>
<tr>
<td width="50%"><img src="docs/screenshots/k8s-02-netpolicy.png" alt="Output of scripts/k8s_netpolicy_test.sh: 10 PASS"><br><sub><b>10 of 10 NetworkPolicy checks pass</b> (<code>scripts/k8s_netpolicy_test.sh</code>) on a cluster whose CNI enforces policies.</sub></td>
<td width="50%"><img src="docs/screenshots/k8s-01-pods.png" alt="kubectl get pods: every Ideon workload Running"><br><sub><b>14 pods Ready</b> on a real cluster: 13 workloads, two gateway replicas, completed scout jobs.</sub></td>
</tr>
</table>

### Rollback you can watch

`scripts/k8s_rollout_demo.sh` deploys a deliberately broken image (`localhost:does-not-exist`), shows the new pod stuck in `ImagePullBackOff` while the old pods keep serving, then runs `kubectl rollout undo` and checks the original image is back.

<img src="docs/screenshots/k8s-03-rollout.png" alt="Rollout demo: broken image never becomes Ready, rollout undo restores the previous image" width="900">

## CI/CD

Two pipelines with different jobs. **GitHub Actions gates every pull request**; **Jenkins delivers `main` to the cluster** and runs the full evaluation nightly.

```mermaid
flowchart LR
    dev["Developer<br/>feature branch"] -->|"pull request"| pr

    subgraph gha["GitHub Actions · pr-checks.yml"]
        direction TB
        pr["python-tests-and-gates<br/>ruff · mypy · pytest<br/>retrieval + behaviour gates"]
        uit["ui-component-tests<br/>vitest · tsc · vite build"]
        dock["docker-and-trivy x10<br/>build every image · scan CRITICAL"]
        evi["eval-image<br/>regression gate in the eval container"]
        k8v["k8s-manifest-validation<br/>kubeconform --strict"]
    end

    pr --> merge{{"all green<br/>merge to main"}}
    uit --> merge
    dock --> merge
    evi --> merge
    k8v --> merge

    merge -->|"SCM poll every 5 min<br/>nightly 02:00"| j1

    subgraph jenkins["Jenkins · Jenkinsfile · Docker"]
        direction TB
        j1["Checkout<br/>tag = commit SHA"] --> j2["Build 10 service images<br/>+ eval image"]
        j2 --> j3["Push to registry"]
        j3 --> j4["Deploy<br/>kubectl apply + set image<br/>rollout status per service"]
        j4 --> j5["Smoke test<br/>all Deployments Available<br/>gateway /ready · services ok"]
        j5 --> j6["Full evaluation Job<br/>nightly or on demand"]
    end

    j4 -.->|"failure"| rb["post failure:<br/>kubectl rollout undo<br/>every service"]
    j5 -.->|"failure"| rb
    j6 --> ok(["Cluster running commit SHA<br/>eval results archived"])

    classDef gate fill:#eef2ff,stroke:#4f46e5,color:#1e1b4b;
    classDef cd fill:#ecfdf5,stroke:#059669,color:#064e3b;
    classDef bad fill:#fef2f2,stroke:#dc2626,color:#7f1d1d;
    class pr,uit,dock,evi,k8v gate;
    class j1,j2,j3,j4,j5,j6 cd;
    class rb bad;
```

### GitHub Actions: [`pr-checks.yml`](.github/workflows/pr-checks.yml)

| Job | What it enforces |
| --- | --- |
| `python-tests-and-gates` | `ruff`, `mypy`, unit and service tests for every service, the retrieval quality gate, behaviour and verdict evaluation gates, and the regression gate against stored baselines |
| `ui-component-tests` | Vitest component tests, TypeScript compile, production build |
| `docker-and-trivy` (matrix of 10) | Builds each image tagged with the commit SHA and **fails on any CRITICAL vulnerability that has a fix** |
| `eval-image` | Builds the evaluation image and runs the regression gate inside it |
| `k8s-manifest-validation` | `kubeconform --strict` over every manifest, including the secrets template and the eval Job |

<img src="docs/screenshots/ci-correct.png" alt="GitHub Actions run: all pr-checks jobs green, including the 10-image Trivy matrix" width="900">

### Jenkins: [`Jenkinsfile`](Jenkinsfile)

Runs in Docker on the developer machine ([`jenkins/`](jenkins): LTS image with the Docker CLI, `kubectl` and Python, plus a local registry). Polls SCM every five minutes and runs nightly.

| Stage | What happens |
| --- | --- |
| Checkout | Resolves the short commit SHA used as the image tag |
| Build and tag | Builds all ten service images and the eval image, tagged by SHA |
| Push | Pushes every image to the registry the cluster pulls from |
| Deploy | `kubectl apply`, creates secrets only if missing, `set image` per service, then `rollout status` per service |
| Smoke test | Every Deployment Available, gateway `/ready`, every service reporting `ok` ([`smoke_test.sh`](scripts/smoke_test.sh)) |
| Full evaluation | Nightly or on demand: runs the eval Job in the cluster and fails the build on a regression ([`check_eval.sh`](scripts/check_eval.sh)) |
| **Post: failure** | `kubectl rollout undo` for every service, so a failed deploy does not leave a broken release serving |
| Post: always | Archives the nightly evaluation JSON |

<img src="docs/screenshots/jenkins-02-green-console-smoke.png" alt="Jenkins build console: deployments met, gateway ready, smoke test passed, full evaluation starting" width="900">

Getting this green on a real cluster surfaced three bugs worth knowing about: a Jenkins base image too old for current plugins, a Debian package that shipped no Docker CLI, and scripts committed as mode `100644`, which failed with `Permission denied` until they were made executable. The failing build and its rollback output are kept in [`docs/screenshots/`](docs/screenshots).

## Evaluation and regression gates

Quality is a build gate, not a slide. [`scripts/eval_gate.py`](scripts/eval_gate.py) re-measures retrieval and verdict behaviour with the *deployed* configuration and exits non-zero if either regresses against the baselines stored in [`eval/results/`](eval/results). It runs in GitHub Actions, in Jenkins, as a Kubernetes Job and locally.

| Suite | What it measures | Current baseline |
| --- | --- | --- |
| Retrieval ([`eval/retrieval`](eval/retrieval)) | Recall@5 and MRR@5 over the committed 2,740-card snapshot | Recall@5 **0.90**, MRR@5 **0.81** (hashed bag-of-words embedder) |
| Verdict tuning ([`eval/verdict_tuning.py`](eval/verdict_tuning.py)) | Confusion matrix of the engine over 36 labelled scenarios, false-GO count | Accuracy **0.78**, **0** false GO on a NO-GO label |
| Behaviour ([`eval/behaviour`](eval/behaviour)) | Recorded failure fixtures: invalid model JSON, retry then valid, empty source, poisoned page, tool timeout | Required check in the PR workflow (green on `main`) |
| Fine-tuning ([`jobs/finetune`](jobs/finetune)) | QLoRA adapter on Qwen2.5-1.5B-Instruct versus the base model | See [`docs/finetune-evaluation.md`](docs/finetune-evaluation.md) |

<table>
<tr>
<td width="50%"><img src="docs/screenshots/eval-01-retrieval.png" alt="Retrieval baseline"></td>
<td width="50%"><img src="docs/screenshots/eval-03-verdict-tuning.png" alt="Verdict tuning confusion matrices"></td>
</tr>
</table>

The verdict labels are drafts that have not been human-verified, so the accuracy figure measures regression against our own proposals rather than ground truth. The gate exists to catch changes that make things worse; it does not claim the engine is right. Details and everything that was *not* measured are in [`docs/known-limits.md`](docs/known-limits.md).

## Observability (AgentOps)

Every run is traced step by step: which agent ran, which tool or model it called, tokens, latency and cost. The UI exposes it under **System & Ops**, and the same data feeds budgets and drift reports.

- **Per-run budgets**: cost, tokens, pages and steps are capped (`MAX_COST_USD_PER_RUN`, and so on). Above a cap the run stops in `waiting_approval` and asks the user instead of spending silently.
- **Registry**: every prompt and rubric is versioned and hashed; the version set is stamped on each verdict.
- **Drift reports** after each scout run, **replay** of recorded runs, and `/metrics` on the gateway.
- **Fallbacks are labelled**: with no model key the agents run clearly marked offline heuristics, so a demo never pretends to be a model's output.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/ui-12-ops-dashboard.png" alt="System and Ops health dashboard: eight services operational"></td>
<td width="50%"><img src="docs/screenshots/ui-14-drift.png" alt="AgentOps: runs, cost, latency, cache, drift status"></td>
</tr>
</table>

## Security and safety

| Layer | Control |
| --- | --- |
| Identity | JWT auth on the gateway; a separate internal token for service-to-service calls; rate limits on the public API |
| Network | Default-deny NetworkPolicy; one internet exit; the UI can only reach the gateway; verified by a script, not assumed |
| Containers | Non-root, seccomp `RuntimeDefault`, no privilege escalation, capabilities dropped; Trivy fails the build on fixable CRITICAL vulnerabilities |
| Secrets | Generated at deploy time, never committed; `.env.example` lists names only |
| Untrusted input | Fetched pages are data: the tool layer strips instructions before any agent sees them, input rails screen prompts, and a poisoned-page fixture is part of the behaviour tests |
| Data | Official APIs only, robots.txt honoured, cards keep a name, public text and URL; Reddit was deliberately not collected because its robots.txt disallows it |
| Spend | Per-run budgets with human approval above the cap |

## Product tour

<table>
<tr>
<td width="50%"><img src="docs/screenshots/readme/discover-run.png" alt="Discover run with live agent stages, budget bar, niche trends and ranked ideas"><br><sub><b>Discover:</b> live agent stages over SSE, a budget bar, niche trends, ranked ideas.</sub></td>
<td width="50%"><img src="docs/screenshots/ui-08-challenge-removed.png" alt="Challenge dialog: claim removed because its cited evidence does not support it"><br><sub><b>Challenge:</b> a user disputes a score; the claim is re-checked against its cited evidence and may be removed, creating a new version.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/ui-13-trace.png" alt="Run trace tab"><br><sub><b>Run trace:</b> every step of a run, from the AgentOps store.</sub></td>
<td width="50%"><img src="docs/screenshots/ui-11-history-compare.png" alt="Compare two ideas side by side"><br><sub><b>Compare:</b> two ideas overlaid, dimension by dimension.</sub></td>
</tr>
</table>

Captions and capture notes for every screenshot, including what was *not* captured, are in [`docs/screenshots/CAPTIONS.md`](docs/screenshots/CAPTIONS.md).

## Run it

### 1. Docker Compose (recommended)

```bash
cp .env.example .env            # optional: add GROQ_API_KEY (and GITHUB_TOKEN); everything also runs without keys
docker compose up -d --build    # UI http://localhost:3000, API http://localhost:8000
PYTHONPATH=".;schemas" python -m jobs.ingest.bulk_ingest --restore data/snapshots/cards.jsonl --kb-url http://localhost:8003
```

The last command loads the committed 2,740-card snapshot (Hacker News, GitHub, Product Hunt, YC) into the KB. Every host port can be remapped (for example `GATEWAY_PORT=18000 UI_PORT=13000`). Stop with `docker compose down`.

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

### 4. Jenkins (local delivery pipeline)

```bash
docker compose -f jenkins/docker-compose.yml up -d --build    # Jenkins on :8081, registry on :5000
```

Add a *Secret file* credential `ideon-kubeconfig`, then create a *Pipeline script from SCM* job pointing at this repository. Setup notes and the security caveat about the mounted Docker socket are in [`jenkins/docker-compose.yml`](jenkins/docker-compose.yml).

### 5. Fine-tuning on Colab

```bash
python scripts/make_colab_bundle.py      # writes ideon_colab_bundle.zip
```

Open `notebooks/colab_run_all.ipynb` in Colab (T4 GPU), run all, upload the bundle when asked, and download `ideon_results.zip`.

### Checks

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

### Configuration

Settings are environment variables or ConfigMaps; [`.env.example`](.env.example) lists every name with no secrets.

| Variable | Used by | Meaning |
| --- | --- | --- |
| `GROQ_API_KEY`, `GROQ_MODEL` | agents, scorer | Hosted model (default `openai/gpt-oss-120b`); without a key every agent uses a clearly labelled offline fallback |
| `JWT_SECRET`, `INTERNAL_TOKEN` | gateway, orchestrator | Auth signing and service-to-service token |
| `DATABASE_URL`, `REDIS_URL` | gateway | Postgres (SQLite by default locally) and cache |
| `QDRANT_URL`, `KB_DATA_DIR`, `KB_DATABASE_URL`, `KB_EMBEDDER`, `KB_RERANK` | kb | Vector store, data volume, embedder and reranker |
| `T_GO`, `T_NO`, `FLOOR`, `MIN_CONFIDENCE` | verdict | Verdict rules |
| `MAX_COST_USD_PER_RUN`, `MAX_TOKENS_PER_RUN`, `MAX_PAGES_PER_RUN`, `MAX_STEPS_PER_RUN` | orchestrator | Run budgets; above them the user is asked to approve |
| `GITHUB_TOKEN`, `PRODUCT_HUNT_TOKEN`, `REDDIT_CLIENT_ID/SECRET` | scouts | Optional API keys |

## Repository layout

```text
services/        gateway · orchestrator · agents · scorer · verdict · kb · scouts · tool-layer · agentops · ui
schemas/         shared Pydantic models and exported JSON Schema
k8s/             namespace, config, data, services, ingress + HPA, CronJobs, NetworkPolicy, eval Job
jenkins/         Jenkins image and compose file (Docker CLI, kubectl, local registry)
Jenkinsfile      continuous delivery pipeline
.github/         pr-checks workflow (tests, gates, Trivy, manifest validation)
scripts/         image build/push, secrets, smoke test, rollout demo, NetworkPolicy test, eval gate
eval/            retrieval, behaviour and verdict evaluation, stored baselines, eval image
jobs/            snapshot ingestion and the fine-tuning pipeline
notebooks/       QLoRA training and evaluation notebooks
rubrics/ prompts/ versioned scoring rubrics and agent prompts
docs/            decisions (ADRs), API contract, diagrams, screenshots, known limits, report
```

## Limitations

Stated up front so nobody reads more into the project than it supports. The full verified-versus-not list is in [`docs/known-limits.md`](docs/known-limits.md).

- Verdicts rest on a small public-web evidence base (2,740 cards) and heuristic estimators. They are decision support for a student project, not market research.
- Retrieval numbers use a hashed bag-of-words embedder; real embeddings and cross-encoder reranking were not measured.
- No fine-tuned model is deployed; the scorer runs the labelled `heuristic-baseline@v1` with a hosted fallback.
- Jenkins ran locally against a Docker Desktop cluster. The failure rollback path is exercised by a demo script but was not triggered by a real failed production deploy, and the nightly timer trigger was not observed firing.
- Resource requests and limits come from one idle snapshot plus one end-to-end run, not a load test. The orchestrator is single-replica.

## Team

Built by **Abdul Mannan Jaffery** ([@MannanJaffery](https://github.com/MannanJaffery)) and **Zain Sheraz** ([@zain10sheraz](https://github.com/zain10sheraz)), working with AI coding assistants; the usage is logged in [`docs/ai-usage-log.md`](docs/ai-usage-log.md) and the split of work in [`docs/contribution-table.md`](docs/contribution-table.md).
