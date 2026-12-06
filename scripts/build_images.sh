#!/usr/bin/env bash
# Build every Ideon image tagged with the short commit SHA (and optionally :latest).
#   scripts/build_images.sh [registry]          e.g. scripts/build_images.sh localhost:5000
# Env: IDEON_TAG overrides the tag; TAG_LATEST=1 also tags :latest; PUSH=1 pushes (see push_images.sh).
set -euo pipefail
cd "$(dirname "$0")/.."

REGISTRY="${1:-${IDEON_REGISTRY:-ideon}}"
TAG="${IDEON_TAG:-$(git rev-parse --short=12 HEAD)}"
if [ -z "${IDEON_TAG:-}" ] && [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  TAG="${TAG}-dirty"
fi
SERVICES="gateway verdict tool-layer kb agents scorer orchestrator agentops scouts ui"

for svc in $SERVICES; do
  echo ">> building ${REGISTRY}/ideon-${svc}:${TAG}"
  docker build -f "services/${svc}/Dockerfile" \
    --label "org.opencontainers.image.revision=${TAG}" \
    -t "${REGISTRY}/ideon-${svc}:${TAG}" .
  if [ "${TAG_LATEST:-0}" = "1" ]; then
    docker tag "${REGISTRY}/ideon-${svc}:${TAG}" "${REGISTRY}/ideon-${svc}:latest"
  fi
done

echo "built tag ${TAG}"
[ "${PUSH:-0}" = "1" ] && exec "$(dirname "$0")/push_images.sh" "${TAG}" "${REGISTRY}"
exit 0
