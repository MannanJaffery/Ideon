declare global {
  interface Window {
    __IDEON_CONFIG__?: { API_BASE_URL?: string };
  }
}

/**
 * Resolve the API base URL at runtime. Order:
 *  1. window.__IDEON_CONFIG__.API_BASE_URL (written by docker-entrypoint.sh into env.js)
 *  2. VITE_API_BASE_URL (build time, handy for dev/e2e)
 *  3. http://localhost:8000 in dev, "/api" when served as a built bundle behind nginx.
 */
export function getApiBaseUrl(): string {
  const runtime = typeof window !== "undefined" ? window.__IDEON_CONFIG__?.API_BASE_URL : undefined;
  const build = import.meta.env.VITE_API_BASE_URL as string | undefined;
  const chosen = runtime || build || (import.meta.env.DEV ? "http://localhost:8000" : "/api");
  return chosen.replace(/\/+$/, "");
}
