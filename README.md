# Ideon — Idea Generator with Go / No-Go

An interactive multi-agent system that helps students discover and validate project ideas (Startup, Portfolio, or Course Project) using real market evidence from **YC directory, Hacker News, GitHub, Product Hunt, and Reddit**.

## Architecture

- **M1 (`services/ui`, `services/gateway`)**: React (Vite + TypeScript) UI + FastAPI API Gateway
- **M2 (`services/gateway`)**: PostgreSQL + Alembic persistence & versioned Redis cache
- **M3 (`services/orchestrator`)**: Discover & Validate workflow state machines with SSE streaming & budget gates
- **M4 (`services/scouts`)**: Multi-source scouts (YC, HN, GitHub, Product Hunt, Reddit)
- **M5 (`services/tool-layer`)**: Single controlled internet egress (allow-list, rate limits, `robots.txt`, cache, prompt-injection sanitiser)
- **M6 / M6i / M7 (`services/kb`)**: Hybrid RAG (Qdrant + Postgres FTS + reranking), ingestion, Niche & Trend Analyst
- **M8 / M9 / M12 (`services/agents`)**: Ideator, Gap Analyst, Skeptic, 4 parallel scorers, Critic & Guardrails
- **M10 / M10t (`services/scorer`, `jobs/finetune`)**: Fine-tuned 1B–3B LoRA scoring model + Groq fallback
- **M11 (`services/verdict`)**: Pure deterministic Verdict Engine (hard gates, weighted score, sensitivity, what-if)
- **M13 (`services/agentops`)**: Trace logging, replay, drift reports, evaluation harness, `/metrics`
- **M14 (`.github/workflows/`, `Jenkinsfile`, `k8s/`)**: CI/CD, container security scans, Kubernetes manifests + `NetworkPolicy`

## Quick Start (Local Development)

1. Copy environment variables:
   ```bash
   cp .env.example .env
   ```
2. Run unit & schema tests:
   ```bash
   pytest schemas/tests services/verdict -q
   ```
3. Start the full stack with Docker Compose:
   ```bash
   docker compose up --build
   ```
4. Deploy to local Kubernetes (`k3d` / `kind` / `minikube`):
   ```bash
   kubectl apply -f k8s/namespace.yaml
   kubectl apply -f k8s/
   ```
