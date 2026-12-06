#!/usr/bin/env bash
# Wait for the ideon-eval Job; fail on Job failure or on regression versus the stored baseline.
# Saves the measured result as eval/results/nightly_<UTC timestamp>.json (Jenkins archives it) and, when the Job's
# EVAL_RESULT_JSON line is present, compares it with eval/results/*.json via the gate itself (the Job exits 1 on regression).
set -euo pipefail
NS="${NAMESPACE:-idea-validator}"
JOB="${JOB:-ideon-eval}"
TIMEOUT="${TIMEOUT:-600}"
cd "$(dirname "$0")/.."

deadline=$((SECONDS + TIMEOUT))
while :; do
  ok="$(kubectl get job "$JOB" -n "$NS" -o jsonpath='{.status.succeeded}' 2>/dev/null || true)"
  bad="$(kubectl get job "$JOB" -n "$NS" -o jsonpath='{.status.failed}' 2>/dev/null || true)"
  [ -n "$ok" ] && [ "$ok" != "0" ] && break
  if [ -n "$bad" ] && [ "$bad" != "0" ]; then break; fi
  [ $SECONDS -ge $deadline ] && { echo "eval job timed out after ${TIMEOUT}s" >&2; break; }
  sleep 5
done

LOGS="$(kubectl logs "job/$JOB" -n "$NS" || true)"
echo "$LOGS"
mkdir -p eval/results
line="$(echo "$LOGS" | grep '^EVAL_RESULT_JSON:' | tail -1 || true)"
if [ -n "$line" ]; then
  out="eval/results/nightly_$(date -u +%Y%m%dT%H%M%SZ).json"
  echo "${line#EVAL_RESULT_JSON:}" > "$out"
  echo "saved $out"
fi
ok="$(kubectl get job "$JOB" -n "$NS" -o jsonpath='{.status.succeeded}' 2>/dev/null || true)"
if [ "${ok:-0}" = "1" ]; then
  echo "Evaluation gate passed (no regression versus eval/results baselines)"
else
  echo "Evaluation gate FAILED" >&2; exit 1
fi
