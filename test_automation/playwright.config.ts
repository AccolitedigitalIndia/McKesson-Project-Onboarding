import { defineConfig, devices } from "@playwright/test";
import {
  authData,
  databaseUrl,
  dbEnabled,
  environment,
  staffEnabled,
  urls,
} from "./support/test-data";

// Staff sign-in hand-off: bff-customer sends staff emails to the staff app's
// /auth/login (with login_hint), which bff-internal answers.
const STAFF_SIGNIN_URL = `${urls.staffWeb}/auth/login`;

// E2E_DB=true: both BFFs use the database (see dbEnabled in support/test-data.ts).
// Otherwise DATABASE_URL is passed as empty, so a developer's shell value can
// never switch the default run onto a database by accident.
const DATABASE_URL = dbEnabled ? databaseUrl() : "";

// How to call poetry for the Python servers. Set E2E_POETRY="python -m poetry"
// when poetry is installed but not on PATH.
const POETRY = process.env.E2E_POETRY ?? "poetry";

// A deployed target (E2E_ENV other than local) is shared with other people:
// fewer parallel browsers, one retry for network blips, and no local servers.
const remote = !environment.startServers;

export default defineConfig({
  testDir: "./tests",
  // Seeds and links the test customers in the database (E2E_DB=true only).
  globalSetup: "./support/global-setup.ts",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : remote ? 1 : 0,
  ...(remote ? { workers: 2 } : {}),
  // Dev servers (Vite, four of them with E2E_STAFF=true) are slow under a
  // parallel run; 5s (the default) is too tight for page-to-page redirects.
  expect: { timeout: 10_000 },
  reporter: [
    ["list"],
    ["html", { open: "never" }],
    ["allure-playwright", { resultsDir: "allure-results", detail: true, suiteTitle: true }],
  ],
  use: {
    baseURL: urls.web,
    trace: "on-first-retry",
    // The testing environment uses a self-signed certificate.
    ignoreHTTPSErrors: environment.ignoreHttpsErrors,
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    // Customer web app (UI specs). Skipped when E2E_BASE_URL points at a running
    // app, or the target is deployed (E2E_ENV).
    ...(remote || process.env.E2E_BASE_URL
      ? []
      : [
          {
            command: "pnpm --filter @lasso/web-customer dev",
            cwd: "..",
            url: urls.web,
            reuseExistingServer: !process.env.CI,
            // Server-side sign-in (the login screens), pointed at the API below.
            env: {
              VITE_AUTH_PROVIDER: "okta",
              VITE_API_BASE_URL: "http://localhost:8000",
              VITE_STAFF_APP_URL: urls.staffWeb,
            },
          },
        ]),
    // bff-customer API (API flow specs). Mock auth on. No database by default
    // (the in-memory fixtures and demo seed); the database with E2E_DB=true.
    // Skipped when E2E_API_URL is set.
    ...(remote || process.env.E2E_API_URL
      ? []
      : [
          {
            command: `${POETRY} run uvicorn app.main:app --app-dir src --port 8000`,
            cwd: "../apps/bff-customer",
            url: `${urls.api}/health`,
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
              // Emails on this domain are staff: handed off to the staff app.
              STAFF_EMAIL_DOMAINS: authData.staff.emailDomain,
              STAFF_SIGNIN_URL,
              COOKIE_SECURE: "false",
              WEB_ORIGIN: urls.web,
              // Placeholders: the mock gateway never calls Okta, but the
              // cookie-login settings must be present to boot.
              OKTA_ISSUER: "https://mock.okta.example/oauth2/default",
              OKTA_CLIENT_ID: "mock-client-id",
              OKTA_CLIENT_SECRET: "mock-client-secret",
              OKTA_REDIRECT_URI: `${urls.web}/auth/callback`,
              DATABASE_URL,
            },
          },
        ]),
    // Staff app (web-internal + bff-internal), only with E2E_STAFF=true.
    // No database needed for the landing pages (they come from the mock
    // sign-in's groups); with E2E_DB=true it uses the database too.
    ...(staffEnabled && !process.env.E2E_STAFF_BASE_URL
      ? [
          {
            command: "pnpm --filter @lasso/web-internal dev",
            cwd: "..",
            url: urls.staffWeb,
            reuseExistingServer: !process.env.CI,
          },
          {
            command: `${POETRY} run uvicorn app.main:app --app-dir src --port 8001`,
            cwd: "../apps/bff-internal",
            url: `${urls.staffApi}/health`,
            reuseExistingServer: !process.env.CI,
            env: {
              ENVIRONMENT: "local",
              // Mock McKesson federation: staff come from mock_staff.json.
              SIGNIN_GATEWAY: "mock",
              WEB_ORIGIN: urls.staffWeb,
              CUSTOMER_SIGNIN_URL: `${urls.web}/login`,
              // The sign-in failure screen (1.10) lives in the customer app.
              LOGIN_FAILURE_URL: `${urls.web}/login/error?who=staff`,
              COOKIE_SECURE: "false",
              OKTA_ISSUER: "https://mock.okta.example/oauth2/default",
              OKTA_CLIENT_ID: "mock-client-id",
              OKTA_CLIENT_SECRET: "mock-client-secret",
              OKTA_REDIRECT_URI: `${urls.staffWeb}/auth/callback`,
              STAFF_ACCESS_GROUPS: "OnBoard-Users",
              STAFF_ROLE_GROUPS: "OnBoard-Admins:admin,OnBoard-Specialists:specialist",
              DATABASE_URL,
            },
          },
        ]
      : []),
  ],
});
