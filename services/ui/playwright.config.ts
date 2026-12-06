import { defineConfig, devices } from "@playwright/test";

const API_PORT = process.env.E2E_API_PORT ?? "8787";
const WEB_PORT = process.env.E2E_WEB_PORT ?? "5174";

/**
 * E2E runs against the built-in mock API (e2e/mock-server.mjs) so no backend is needed.
 * Set E2E_API_BASE_URL to run the same specs against a real gateway instead.
 */
export default defineConfig({
  testDir: "./e2e",
  testMatch: /.*\.spec\.ts/,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    trace: "retain-on-failure",
    viewport: { width: 1280, height: 800 },
  },
  projects: [
    { name: "chromium", testIgnore: /(screenshots|live)\.spec/, use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } } },
    { name: "screenshots", testMatch: /screenshots\.spec/, use: { ...devices["Desktop Chrome"] } },
  ],
  webServer: [
    {
      command: "node e2e/mock-server.mjs",
      url: `http://localhost:${API_PORT}/health`,
      env: { PORT: API_PORT, MOCK_SPEED: process.env.MOCK_SPEED ?? "4" },
      reuseExistingServer: !process.env.CI,
      timeout: 20_000,
    },
    {
      command: `npm run dev -- --port ${WEB_PORT} --strictPort`,
      url: `http://localhost:${WEB_PORT}`,
      env: { VITE_API_BASE_URL: process.env.E2E_API_BASE_URL ?? `http://localhost:${API_PORT}` },
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
  ],
});
