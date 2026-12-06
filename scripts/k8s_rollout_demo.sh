#!/usr/bin/env bash
# Rolling-update + automatic-rollback demo on the gateway.
#   1. roll to a deliberately broken image tag -> new pods never become Ready; maxUnavailable=0 keeps old pods serving
#   2. rollout status times out -> `kubectl rollout undo` -> old ReplicaSet restored
#   3. roll forward to a good tag
# Usage: scripts/k8s_rollout_demo.sh [good-image] (default: the image currently deployed)
set -euo pipefail
NS="${NAMESPACE:-idea-validator}"
DEP=gateway
GOOD="${1:-$(kubectl get deploy/$DEP -n "$NS" -o jsonpath='{.spec.template.spec.containers[0].image}')}"
BAD="${GOOD%:*}:does-not-exist"  # strip only the tag (the registry may contain a port)
PF_PORT="${PF_PORT:-18080}"

echo "== current: $GOOD"
kubectl rollout status deploy/$DEP -n "$NS" --timeout=120s

echo "== rolling to broken image $BAD"
kubectl set image deploy/$DEP "$DEP=$BAD" -n "$NS"
if kubectl rollout status deploy/$DEP -n "$NS" --timeout=45s; then
  echo "unexpected: broken image rolled out"; exit 1
fi

echo "== old pods still serving during failed rollout?"
kubectl port-forward -n "$NS" svc/$DEP "$PF_PORT:8000" >/dev/null 2>&1 &
PF=$!
trap 'kill $PF 2>/dev/null || true' EXIT
sleep 3
curl -fsS "http://127.0.0.1:$PF_PORT/ready" && echo
kubectl get pods -n "$NS" -l app=$DEP

echo "== rolling back"
kubectl rollout undo deploy/$DEP -n "$NS"
kubectl rollout status deploy/$DEP -n "$NS" --timeout=120s
echo "image after undo: $(kubectl get deploy/$DEP -n "$NS" -o jsonpath='{.spec.template.spec.containers[0].image}')"
kubectl rollout history deploy/$DEP -n "$NS" | tail -5
echo "rollback demo OK"
