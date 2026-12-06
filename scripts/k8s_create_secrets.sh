#!/usr/bin/env bash
# Create (or rotate) the ideon-secrets Secret with random values. Never prints secret values.
#   GROQ_API_KEY=... GITHUB_TOKEN=... scripts/k8s_create_secrets.sh
# Existing secret is kept unless FORCE=1 (rotating POSTGRES_PASSWORD on an existing volume would lock the DB out).
set -euo pipefail
NS="${NAMESPACE:-idea-validator}"
kubectl get namespace "$NS" >/dev/null 2>&1 || kubectl create namespace "$NS"
if kubectl -n "$NS" get secret ideon-secrets >/dev/null 2>&1 && [ "${FORCE:-0}" != "1" ]; then
  echo "secret ideon-secrets already exists (FORCE=1 to replace)"; exit 0
fi
rand() { python -c "import secrets,sys; print(secrets.token_hex(int(sys.argv[1])))" "$1"; }
PG="$(rand 16)"
kubectl -n "$NS" create secret generic ideon-secrets --dry-run=client -o yaml \
  --from-literal=POSTGRES_PASSWORD="$PG" \
  --from-literal=DATABASE_URL="postgresql+psycopg://ideon:${PG}@postgres:5432/ideon" \
  --from-literal=JWT_SECRET="$(rand 32)" \
  --from-literal=INTERNAL_TOKEN="$(rand 24)" \
  --from-literal=GROQ_API_KEY="${GROQ_API_KEY:-}" \
  --from-literal=GITHUB_TOKEN="${GITHUB_TOKEN:-}" \
  --from-literal=PRODUCT_HUNT_TOKEN="${PRODUCT_HUNT_TOKEN:-}" | kubectl apply -f - >/dev/null
echo "secret ideon-secrets created in namespace $NS"
