import { defineConfig, devices } from "@playwright/test";

/**
 * Runs e2e/live.spec.ts against an already running real stack (no mock server, no web server).
 *   LIVE_WEB_URL  UI origin       (default http://127.0.0.1:5173)
 *   LIVE_API_URL  gateway origin  (default http://127.0.0.1:8000)
 */
export default defineConfig({
  testDir: "./e2e",
  testMatch: /live\.spec\.ts/,
  timeout: 360_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.LIVE_WEB_URL ?? "http://127.0.0.1:5173",
    trace: "retain-on-failure",
    ...devices["Desktop Chrome"],
    viewport: { width: 1280, height: 800 },
  },
});
