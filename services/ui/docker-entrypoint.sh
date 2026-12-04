#!/bin/sh
set -e
API_URL="${API_BASE_URL:-http://localhost:8000}"
echo "window.__IDEON_CONFIG__ = { API_BASE_URL: \"${API_URL}\" };" > /usr/share/nginx/html/env.js
exec nginx -g "daemon off;"
