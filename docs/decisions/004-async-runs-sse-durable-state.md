# ADR-004: Asynchronous runs, Server-Sent Events and durable run state (M3)

- **Status**: Accepted
- **Context**: A validation run calls scouts, the knowledge base, several scorers and the verdict engine; it can take
  minutes, may pause for a clarifying question or a budget approval, and the orchestrator pod can be restarted
  (rolling update, OOM) while a run is in flight.
- **Options**: (1) one blocking HTTP request per run, (2) polling a run status endpoint, (3) start the run in the
  background and stream progress as Server-Sent Events, keeping run state outside process memory.
- **Decision**: Option 3.
  - `POST /validate` (gateway) returns a `run_id` immediately; the orchestrator executes the workflow in the background.
  - `GET /runs/{id}/events` streams SSE. Events carry a sequence number; past events are replayed first (the gateway
    forwards `Last-Event-ID`), live events follow, `: heartbeat` comments keep proxies from closing the connection.
    The browser's `EventSource` cannot set headers, so the JWT travels as `?token=` on this one route.
  - Run state, per-step outputs, recordings and the step cache are persisted by `services/orchestrator/src/store.py`:
    Redis when reachable, atomic JSON files under `STATE_DIR` (a PVC in Kubernetes / a named volume in compose) otherwise.
    On start the engine's `recover()` resumes runs that were mid-flight; completed steps are skipped.
  - Clarifying questions and budget approvals are states of the run (`waiting_clarification`, `waiting_approval`),
    answered through `POST /runs/{id}/answer` and `/approve`.
  - nginx (UI container) and the ingress disable response buffering for `/api` so events arrive unbuffered.
- **Verified**: orchestrator tests cover the SSE stream, replay, budget approval and state-store retry
  (`services/orchestrator/tests`); the end-to-end flow was run against the docker-compose stack (see README).
- **Not measured**: behaviour with many concurrent runs, or with several orchestrator replicas (the PVC is
  ReadWriteOnce and the deployment is single-replica).
- **Cost**: a stateful orchestrator (volume + Redis), an extra authentication path for `EventSource`, and the need to
  make every step idempotent so it can be resumed.
- **AI use**: designed and implemented with an AI coding assistant; the author reviewed the flow end to end.
