import { defineConfig, devices } from "@playwright/test";
import { config } from "./support/config";
import {
  authData,
  databaseUrl,
  dbEnabled,
  environment,
  features,
  sessionIdleSeconds,
  sessionWarningSeconds,
  urls,
} from "./support/test-data";

// Staff sign-in hand-off: bff-customer sends staff emails to the staff app's
// /auth/login (with login_hint), which bff-internal answers.
const STAFF_SIGNIN_URL = `${urls.staffWeb}/auth/login`;

// E2E_DB=true: the customer API uses the database (see dbEnabled in support/test-data.ts).
// Otherwise DATABASE_URL is passed as empty, so a developer's shell value can
// never switch the default run onto a database by accident.
const DATABASE_URL = dbEnabled ? databaseUrl() : "";

// How to call poetry for the Python servers. Set E2E_POETRY="python -m poetry"
// when poetry is installed but not on PATH.
const POETRY = config.poetry;

// A deployed target (E2E_ENV other than local) is shared with other people:
// fewer parallel browsers, one retry for network blips, and no local servers.
const remote = !environment.startServers;

// A server already running on a port the suite needs is an error unless you say it may be reused
// (E2E_REUSE_SERVERS=true): a reused dev server carries its own code and settings, and the mock
// sign-in specs then fail without saying why. Move the web app instead: E2E_WEB_PORT.
const reuseServers = config.reuseServers;

export default defineConfig({
  testDir: "./tests",
  // Seeds and links the test customers in the database (E2E_DB=true only).
  globalSetup: "./support/global-setup.ts",
  // Deployed target: removes the run's +e2e- test users from Okta (frees the slots).
  globalTeardown: "./support/global-teardown.ts",
  fullyParallel: true,
  forbidOnly: config.ci,
  retries: config.ci ? 2 : remote ? 1 : 0,
  ...(remote ? { workers: 2 } : {}),
  // Dev servers (Vite) are slow under a
  // parallel run; 5s (the default) is too tight for page-to-page redirects.
  expect: { timeout: 10_000 },
  reporter: [
    ["list"],
    ["./support/summary-reporter.ts"],
    ["json", { outputFile: "test-output/results.json" }],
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
  // A dev server already running on 5173/8000/5174/8001 (your own `pnpm dev`) now stops the run
  // with an error instead of being reused silently (E2E_REUSE_SERVERS=true brings that back).
  // Stop it, or move the customer web app: E2E_WEB_PORT=5183 (the API stays on 8000: the web dev proxy is fixed to it).
  // After pulling dev, rebuild the shared JS packages (pnpm build, or
  // pnpm --filter "./packages/js/**" build): the web app imports their dist.
  webServer: [
    // Customer web app (UI specs). Skipped when E2E_BASE_URL points at a running
    // app, or the target is deployed (E2E_ENV).
    ...(remote || config.urls.web
      ? []
      : [
          {
            command: `pnpm --filter @mckesson/web-customer dev --port ${new URL(urls.web).port}`,
            cwd: "..",
            url: urls.web,
            reuseExistingServer: reuseServers,
            env: {
              VITE_API_BASE_URL: urls.api.replace("127.0.0.1", "localhost"),
              // The mock sign-in is the gateway transport (a developer's .env may say okta_js).
              VITE_SIGNIN_TRANSPORT: "gateway",
              VITE_STAFF_APP_URL: urls.staffWeb,
            },
          },
        ]),
    // bff-customer API with the local mock sign-in (SIGNIN_GATEWAY=mock, only
    // with ENVIRONMENT=local; back on dev for the UI/UX team, #38): the mock
    // users in apps/mckesson-onboard-bff-customer/src/app/mock/users.py sign in with the shared
    // password and code from test-data/auth.json, with no Okta call. No mock
    // token (MPL-351). No database by default (in-memory fixtures); the
    // database with E2E_DB=true. Skipped when E2E_API_URL is set.
    ...(remote || config.urls.api
      ? []
      : [
          {
            command: `${POETRY} run uvicorn app.main:app --app-dir src --port 8000`,
            cwd: "../apps/mckesson-onboard-bff-customer",
            url: `${urls.api}/health`,
            reuseExistingServer: reuseServers,
            env: {
              ENVIRONMENT: "local",
              // In-process sessions: allowed only with ENVIRONMENT=local; the
              // default (db) refuses to boot without its keys and a database.
              SESSION_BACKEND: "memory",
              // AC5 session limits (MPL-347): 5 minutes idle, warning 1 minute
              // before (the in-memory default is 30 minutes).
              SESSION_IDLE_SECONDS: String(sessionIdleSeconds),
              SESSION_WARNING_SECONDS: String(sessionWarningSeconds),
              // Local mock sign-in: every mock user signs in with these values.
              SIGNIN_GATEWAY: "mock",
              MOCK_SIGNIN_PASSWORD: authData.signin.password,
              MOCK_SIGNIN_CODE: authData.signin.code,
              // Emails on this domain are staff: handed off to the staff app.
              STAFF_EMAIL_DOMAINS: authData.staff.emailDomain,
              STAFF_SIGNIN_URL,
              COOKIE_SECURE: "false",
              WEB_ORIGIN: urls.web,
              CORS_ORIGINS: urls.web,
              // Placeholders: the mock gateway never calls Okta, but the
              // cookie-login settings must be present to boot.
              OKTA_ISSUER: "https://okta.invalid/oauth2/default",
              OKTA_CLIENT_ID: "e2e-client-id",
              OKTA_CLIENT_SECRET: "e2e-client-secret",
              OKTA_REDIRECT_URI: `${urls.web}/auth/callback`,
              DATABASE_URL,
            },
          },
        ]),
    // Staff app (web-internal + bff-internal) with the local staff mock
    // sign-in (#38): GET /auth/login?login_hint=<email> signs in a mock staff
    // member from apps/mckesson-onboard-bff-internal/src/app/mock/users.py, no Okta call.
    // Skipped when E2E_STAFF_BASE_URL is set or the target has no staff sign-in.
    ...(remote || config.urls.staffWeb || !features.staffSignin
      ? []
      : [
          {
            command: "pnpm --filter @mckesson/web-internal dev",
            cwd: "..",
            url: urls.staffWeb,
            reuseExistingServer: reuseServers,
            // Where the staff app sends a signed-out visitor: the customer app's email screen. Its
            // own .env fixes port 5173, which is wrong when E2E_WEB_PORT moves the customer app.
            env: {
              VITE_SIGNIN_URL: `${urls.web}/login`,
              VITE_CUSTOMER_APP_URL: urls.web,
            },
          },
          {
            // web-internal's dev proxy always targets port 8001 (apps/web-internal/vite.config.ts).
            command: `${POETRY} run uvicorn app.main:app --app-dir src --port 8001`,
            cwd: "../apps/mckesson-onboard-bff-internal",
            url: `${urls.staffApi}/health`,
            reuseExistingServer: reuseServers,
            env: {
              ENVIRONMENT: "local",
              SESSION_BACKEND: "memory",
              SIGNIN_GATEWAY: "mock",
              WEB_ORIGIN: urls.staffWeb,
              // The shared email screen (0.1) and the failure screen (1.10)
              // live in the customer app.
              CUSTOMER_SIGNIN_URL: `${urls.web}/login`,
              LOGIN_FAILURE_URL: `${urls.web}/login/error?who=staff`,
              STAFF_PENDING_URL: `${urls.staffWeb}/role-pending`,
              COOKIE_SECURE: "false",
              OKTA_ISSUER: "https://okta.invalid/oauth2/default",
              OKTA_CLIENT_ID: "e2e-client-id",
              OKTA_CLIENT_SECRET: "e2e-client-secret",
              OKTA_REDIRECT_URI: `${urls.staffWeb}/auth/callback`,
              DATABASE_URL,
            },
          },
        ]),
  ],
});
