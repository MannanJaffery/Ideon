# Kubernetes requests and limits: what was measured

Measured on 2026-12-06 on the Docker Desktop cluster (namespace `idea-validator`, 14 pods, no metrics-server, so
`kubectl top` is unavailable). Memory is each pod's cgroup `memory.current`, read with
`kubectl exec <pod> -- cat /sys/fs/cgroup/memory.current`, taken once while the stack was idle after the end-to-end
Validate flow had been run. For the two gateway replicas the larger value is shown.

| Workload | Request (CPU / memory) | Limit (CPU / memory) | Measured memory | Share of limit | vs request |
| --- | --- | --- | --- | --- | --- |
| agentops | 25m / 48 Mi | 250m / 128 Mi | 42 Mi | 33% | within request |
| agents | 50m / 64 Mi | 500m / 192 Mi | 49 Mi | 25% | within request |
| gateway | 100m / 96 Mi | 500m / 256 Mi | 81 Mi | 31% | within request |
| kb | 100m / 256 Mi | 500m / 768 Mi | 460 Mi | 60% | above request |
| orchestrator | 100m / 96 Mi | 500m / 256 Mi | 52 Mi | 20% | within request |
| postgres | 50m / 64 Mi | 500m / 256 Mi | 52 Mi | 20% | within request |
| qdrant | 50m / 256 Mi | 500m / 768 Mi | 109 Mi | 14% | within request |
| redis | 10m / 16 Mi | 200m / 64 Mi | 20 Mi | 31% | above request |
| scorer | 25m / 48 Mi | 250m / 192 Mi | 40 Mi | 21% | within request |
| scouts | 25m / 48 Mi | 250m / 192 Mi | 44 Mi | 23% | within request |
| tool-layer | 25m / 48 Mi | 250m / 128 Mi | 56 Mi | 44% | above request |
| ui | 10m / 16 Mi | 200m / 64 Mi | 13 Mi | 20% | within request |
| verdict | 25m / 48 Mi | 250m / 128 Mi | 44 Mi | 34% | within request |

## How to read this
- Every workload sits well below its memory limit (the highest share is `kb` at about 60%), so none is at risk of an
  OOM kill in the measured state.
- `kb`, `redis`, `tool-layer` are above their memory **request**: the request only guarantees scheduling headroom, so
  it is low for those three but harmless on a one-node cluster. Raising them would be the first adjustment under load.
- `memory.current` includes page cache, so it slightly over-states the working set.

## Not measured
- **CPU**: no CPU numbers were taken (no metrics-server, no load test); CPU requests and limits are conservative
  estimates from the `docker stats` snapshot of the compose run, not measurements under load.
- **Peak or sustained load**, several concurrent runs, and the nightly evaluation Job.
- To repeat: `kubectl top pods -n idea-validator` after installing metrics-server, under a load of several concurrent runs.
