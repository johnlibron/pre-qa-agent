import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against the real API (offline judge, fresh database) and a production build
 * of the web app.
 */
export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results",
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: "http://localhost:3200",
    trace: "retain-on-failure",
    viewport: { width: 1440, height: 900 },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
  webServer: [
    {
      name: "api",
      command: "rm -rf data/e2e.db data/e2e-rules data/e2e-rules-drafts data/e2e-files && .venv/bin/uvicorn app.main:app --port 8200",
      cwd: "../backend",
      env: {
        DATABASE_URL: "sqlite:///data/e2e.db",
        CUSTOM_RULES_DIR: "data/e2e-rules",
        RULE_DRAFTS_DIR: "data/e2e-rules-drafts",
        FILES_DIR: "data/e2e-files",
        PREQA_MODEL: "offline",
        OFFLINE_DELAY_SECONDS: "0.2",
        WEB_ORIGINS: "http://localhost:3200",
      },
      url: "http://localhost:8200/up",
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      name: "web",
      command: "npm run build && npm start",
      env: { PORT: "3200", NEXT_PUBLIC_API_URL: "http://localhost:8200" },
      url: "http://localhost:3200",
      reuseExistingServer: !process.env.CI,
      timeout: 240_000,
    },
  ],
});
