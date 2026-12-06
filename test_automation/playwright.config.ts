import { defineConfig, devices } from "@playwright/test";
import { authData, databaseUrl, dbEnabled, environment, urls } from "./support/test-data";

// Staff sign-in hand-off: bff-customer sends staff emails to the staff app's
// /auth/login (with login_hint), which bff-internal answers.
const STAFF_SIGNIN_URL = `${urls.staffWeb}/auth/login`;

// E2E_DB=true: the customer API uses the database (see dbEnabled in support/test-data.ts).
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
  // Dev servers (Vite) are slow under a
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
            command: "pnpm --filter @onboard/web-customer dev",
            cwd: "..",
            url: urls.web,
            reuseExistingServer: !process.env.CI,
            env: {
              VITE_API_BASE_URL: "http://localhost:8000",
              VITE_STAFF_APP_URL: urls.staffWeb,
            },
          },
        ]),
    // bff-customer API. The app has no mock sign-in or mock token any more
    // (MPL-351): customer sign-in needs Okta, so locally the customer
    // password/code steps answer 503 and the specs that need them skip. The
    // staff hand-off still works (it needs no identity provider). No database
    // by default (in-memory fixtures); the database with E2E_DB=true.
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
              // In-process sessions: allowed only with ENVIRONMENT=local; the
              // default (db) refuses to boot without its keys and a database.
              SESSION_BACKEND: "memory",
              // Emails on this domain are staff: handed off to the staff app.
              STAFF_EMAIL_DOMAINS: authData.staff.emailDomain,
              STAFF_SIGNIN_URL,
              COOKIE_SECURE: "false",
              WEB_ORIGIN: urls.web,
              CORS_ORIGINS: urls.web,
              // Placeholders: nothing here signs in through Okta, but the
              // cookie-login settings must be present to boot.
              OKTA_ISSUER: "https://okta.invalid/oauth2/default",
              OKTA_CLIENT_ID: "e2e-client-id",
              OKTA_CLIENT_SECRET: "e2e-client-secret",
              OKTA_REDIRECT_URI: `${urls.web}/auth/callback`,
              DATABASE_URL,
            },
          },
        ]),
    // The staff app (web-internal + bff-internal) is no longer started: its
    // mock McKesson sign-in was removed (MPL-351), so its landing pages need a
    // staff Okta app. The hand-off specs stub it instead.
  ],
});
