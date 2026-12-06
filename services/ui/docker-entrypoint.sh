#!/bin/sh
# Writes runtime config + nginx.conf to /tmp/ideon (writable even with a read-only root filesystem), then starts nginx.
set -eu
RUN_DIR=/tmp/ideon
mkdir -p "$RUN_DIR"

GATEWAY_UPSTREAM="${GATEWAY_UPSTREAM:-gateway:8000}"
# Default: the browser talks to /api on the same origin and nginx proxies to the gateway.
API_URL="${API_BASE_URL:-/api}"
export GATEWAY_UPSTREAM

printf 'window.__IDEON_CONFIG__ = { API_BASE_URL: "%s" };\n' "$API_URL" > "$RUN_DIR/env.js"
envsubst '${GATEWAY_UPSTREAM}' < /etc/nginx/ideon.conf.template > "$RUN_DIR/nginx.conf"

exec nginx -c "$RUN_DIR/nginx.conf" -g 'daemon off;'
