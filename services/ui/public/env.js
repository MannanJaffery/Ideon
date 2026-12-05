// Runtime configuration. docker-entrypoint.sh overwrites this file at container start.
// Leave API_BASE_URL empty to auto-detect: http://localhost:8000 in `npm run dev`, "/api" for a built bundle.
window.__IDEON_CONFIG__ = {
  API_BASE_URL: ""
};
