#!/bin/sh
set -e
TAG="${1:?tag required}"
REGISTRY="${2:-localhost:5000}"
for svc in gateway verdict tool-layer kb agents scorer orchestrator agentops scouts ui; do
  docker push "${REGISTRY}/ideon-${svc}:${TAG}"
done
