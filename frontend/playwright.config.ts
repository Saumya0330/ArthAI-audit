import { defineConfig, devices } from "@playwright/test";

/**
 * E2E against the real backend (FRONTEND_PLAN §13). Start the backend first
 * (`python scripts/dev_server.py` with AUDIT_DATABASE_URL pointing at a seeded database), then
 * `npm run e2e`. The Vite dev server is started automatically.
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:5173",
    trace: "retain-on-failure",
    viewport: { width: 1440, height: 900 },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
  webServer: {
    command: "npm run dev",
    url: "http://localhost:5173",
    reuseExistingServer: true,
    timeout: 120_000,
  },
});
