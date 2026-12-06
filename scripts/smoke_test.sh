#!/usr/bin/env bash
# Post-deploy smoke test: every Deployment is Available and the gateway answers /ready (DB reachable) and
# /system/status through a port-forward. Exit non-zero on any failure.
set -euo pipefail
NS="${NAMESPACE:-idea-validator}"
PF_PORT="${PF_PORT:-18000}"

kubectl get pods -n "$NS"
for d in $(kubectl get deploy -n "$NS" -o jsonpath='{.items[*].metadata.name}'); do
  kubectl wait --for=condition=Available "deploy/$d" -n "$NS" --timeout=120s
done

kubectl port-forward -n "$NS" svc/gateway "${PF_PORT}:8000" >/dev/null 2>&1 &
PF=$!
trap 'kill $PF 2>/dev/null || true' EXIT
for _ in $(seq 1 20); do
  curl -fsS "http://127.0.0.1:${PF_PORT}/health" >/dev/null 2>&1 && break
  sleep 1
done

echo "gateway /ready:  $(curl -fsS "http://127.0.0.1:${PF_PORT}/ready")"
STATUS="$(curl -fsS "http://127.0.0.1:${PF_PORT}/system/status")"
echo "$STATUS" | python -c "
import json, sys
services = json.load(sys.stdin)['services']
down = [s['name'] for s in services if s['status'] != 'ok']
print('services:', {s['name']: s['status'] for s in services})
sys.exit(1 if down else 0)
" || { echo "smoke test FAILED: unhealthy services" >&2; exit 1; }
echo "Smoke test passed"
