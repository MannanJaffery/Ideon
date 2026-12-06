# ADR-003: Frontend + Modular Backend Service Grouping

- **Status**: Accepted
- **Context**: Splitting every single agent function (Ideator, Gap Analyst, Skeptic, 4 Scorers, Critic) into 14+ separate containers would exhaust local RAM/CPU on a laptop Kubernetes cluster.
- **Options**: (1) 14+ micro-containers, (2) Monolith, (3) Frontend + Modular Backend (10 deployable images).
- **Decision**: Group cohesive agent loops in `services/agents/` and KB+Ingestion+Analyst in `services/kb/`, while keeping M11 Verdict Engine, M5 Tool Layer, M10 Scorer, M3 Orchestrator, M1 Gateway, and M1 UI as independent containers.
- **Why**: Preserves every critical security/architectural boundary (M5 internet isolation, M11 determinism, independent Dockerfiles) while keeping local Kubernetes resource usage low.
- **Cost**: Agents share a single deployment lifecycle within `services/agents/`.
- **AI use**: Architectural trade-offs discussed and decided by the team; ADR formatted with AI assistance.
