#!/usr/bin/env bash
# Verifies the NetworkPolicies by probing from inside pods. Exit 1 if any expectation fails.
# NOTE: a CNI without NetworkPolicy support (e.g. old kindnet) silently ignores the policies; the "denied"
# checks then FAIL, which is the correct signal that the cluster does not enforce them.
set -euo pipefail
NS="${NAMESPACE:-idea-validator}"
fail=0

probe() { # probe <deploy> <url>  -> exit 0 if HTTP reachable within 4s
  kubectl exec -n "$NS" "deploy/$1" -- python -c \
    "import urllib.request,sys
try:
    urllib.request.urlopen('$2', timeout=4); sys.exit(0)
except urllib.error.HTTPError: sys.exit(0)
except Exception: sys.exit(1)" >/dev/null 2>&1
}
probe_ui() { # nginx image has wget, no python
  kubectl exec -n "$NS" deploy/ui -- wget -q -T 4 -O - "$1" >/dev/null 2>&1
}
expect() { # expect allow|deny <description> <command...>
  local want="$1" desc="$2"; shift 2
  if "$@"; then got=allow; else got=deny; fi
  if [ "$got" = "$want" ]; then echo "PASS  $desc ($got)"; else echo "FAIL  $desc (wanted $want, got $got)"; fail=1; fi
}

expect allow "ui -> gateway:8000"                      probe_ui http://gateway:8000/health
expect deny  "ui -> verdict:8006 (ui may only reach gateway)" probe_ui http://verdict:8006/health
expect deny  "ui -> internet"                           probe_ui https://example.com
expect allow "gateway -> verdict:8006"                  probe gateway http://verdict:8006/health
expect allow "orchestrator -> kb:8003"                  probe orchestrator http://kb:8003/health
expect allow "scouts -> tool-layer:8002"                probe scouts http://tool-layer:8002/health
expect deny  "verdict -> internet (default-deny egress)" probe verdict https://example.com
expect deny  "gateway -> internet"                      probe gateway https://example.com
expect deny  "scouts -> internet (only tool-layer may fetch)" probe scouts https://example.com
expect allow "tool-layer -> internet"                   probe tool-layer https://example.com

[ "$fail" = 0 ] && echo "NetworkPolicy checks passed" || { echo "NetworkPolicy checks FAILED"; exit 1; }
