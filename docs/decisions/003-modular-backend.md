# ADR-003: Frontend plus a modular backend of nine services (ten images with the UI)

- **Status**: Accepted
- **Context**: The specification names fourteen modules (M1-M14). One container per module would cost a laptop
  Kubernetes cluster more memory than it can spare, but some boundaries must stay real: internet egress only through the
  tool layer, a deterministic verdict engine, and one Dockerfile per deployable unit.
- **Options**: (1) one container per module, (2) a single monolith, (3) cohesive modules grouped into services.
- **Decision**: Option 3. `services/agents` holds the ideator, gap analyst, skeptic, four scorer agents and critic
  (M8, M9, M12); `services/kb` holds the knowledge base, ingestion and niche analyst (M6, M6i, M7). The gateway
  (M1/M2), orchestrator (M3), scouts (M4), tool layer (M5), scorer (M10), verdict engine (M11) and AgentOps (M13) are
  separate services. Result: nine Python services plus the UI, each with its own Dockerfile.
- **Why**: the NetworkPolicy that confines public-internet egress to `tool-layer` and the determinism of M11 stay
  enforceable per pod.
- **Measured**: `docker stats` of the compose run is recorded in `k8s/RESOURCES.md` (requests/limits derive from it).
  No comparison against a one-container-per-module layout was run, so no saving is claimed.
- **Cost**: the agents share one deployment lifecycle; the KB service bundles three modules.
- **AI use**: the grouping was proposed by an AI coding assistant and accepted by the author.
