#!/bin/sh
set -e
NS="idea-validator"
kubectl get pods -n "$NS"
kubectl exec -n "$NS" deploy/gateway -- python -c "import urllib.request; print(urllib.request.urlopen('http://verdict:8006/health').read().decode())"
kubectl exec -n "$NS" deploy/gateway -- python -c "import urllib.request; print(urllib.request.urlopen('http://gateway:8000/ready').read().decode())"
echo "Smoke test passed!"
