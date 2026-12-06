#!/usr/bin/env bash
# Push every Ideon image (and the eval image when present) for a tag.   scripts/push_images.sh <tag> [registry]
set -euo pipefail
TAG="${1:?tag required}"
REGISTRY="${2:-localhost:5000}"
for svc in gateway verdict tool-layer kb agents scorer orchestrator agentops scouts ui eval; do
  if docker image inspect "${REGISTRY}/ideon-${svc}:${TAG}" >/dev/null 2>&1; then
    docker push "${REGISTRY}/ideon-${svc}:${TAG}"
  elif [ "$svc" != "eval" ]; then
    echo "missing image ${REGISTRY}/ideon-${svc}:${TAG}" >&2; exit 1
  fi
done
