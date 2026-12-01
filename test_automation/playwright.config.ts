import { defineConfig, devices } from "@playwright/test";
import { authData } from "./support/test-data";

const webURL = process.env.E2E_BASE_URL ?? "http://localhost:5173";
const apiURL = process.env.E2E_API_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  testDir: "./tests",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  reporter: [
    ["list"],
    ["html", { open: "never" }],
    ["allure-playwright", { resultsDir: "allure-results", detail: true, suiteTitle: true }],
  ],
  use: {
    baseURL: webURL,
    trace: "on-first-retry",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    // Web app (UI specs). Skipped when E2E_BASE_URL points at a running app.
    ...(process.env.E2E_BASE_URL
      ? []
      : [
          {
            command: "pnpm --filter @lasso/web-customer dev",
            cwd: "..",
            url: webURL,
            reuseExistingServer: !process.env.CI,
            // Server-side sign-in (the login screens), pointed at the API below.
            env: {
              VITE_AUTH_PROVIDER: "okta",
              VITE_API_BASE_URL: "http://localhost:8000",
            },
          },
        ]),
    // bff-customer API (API flow specs). Mock auth on, no database: the
    // in-memory fixtures and demo seed are used. Skipped when E2E_API_URL is set.
    ...(process.env.E2E_API_URL
      ? []
      : [
          {
            command: "poetry run uvicorn app.main:app --app-dir src --port 8000",
            cwd: "../apps/bff-customer",
            url: `${apiURL}/health`,
            reuseExistingServer: !process.env.CI,
            env: {
              ENVIRONMENT: "local",
              MOCK_AUTH: "true",
              JWT_SECRET: "local-e2e-only-secret",
              DEMO_MODE: "false",
              // Mock sign-in gateway for the UI login flow (local only).
              SIGNIN_GATEWAY: "mock",
              MOCK_SIGNIN_PASSWORD: authData.signin.password,
              MOCK_SIGNIN_CODE: authData.signin.code,
              COOKIE_SECURE: "false",
              WEB_ORIGIN: webURL,
              // Placeholders: the mock gateway never calls Okta, but the
              // cookie-login settings must be present to boot.
              OKTA_ISSUER: "https://mock.okta.example/oauth2/default",
              OKTA_CLIENT_ID: "mock-client-id",
              OKTA_CLIENT_SECRET: "mock-client-secret",
              OKTA_REDIRECT_URI: `${webURL}/auth/callback`,
            },
          },
        ]),
  ],
});
