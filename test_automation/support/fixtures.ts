import { ActivationPage } from "./pages/activation-page";
import { RecoveryPage } from "./pages/recovery-page";
import { LoginPage } from "./pages/login-page";
import { SalesReviewPage } from "./pages/sales-review-page";
import { StaffQueuePage } from "./pages/staff-queue-page";
import { WfConsolePage } from "./pages/wf-console-page";
import { signInAs, type SignInAs } from "./auth";
import { request, test as base, type APIRequestContext } from "@playwright/test";
import { createHash } from "node:crypto";
import { environment, urls } from "./test-data";

// An API client for the target's API. Specs call paths such as "/health"; the
// base may carry a path prefix (the testing environment serves the API under
// /api), which Playwright's own baseURL would drop for a path starting with
// "/". So the base is joined here. The config's `use` options do not reach
// request.newContext, so the certificate setting is passed here too.
const REQUEST_METHODS = new Set(["get", "post", "put", "patch", "delete", "head", "fetch"]);

export async function newApiContext(baseURL: string = urls.api): Promise<APIRequestContext> {
  const ctx = await request.newContext({ ignoreHTTPSErrors: environment.ignoreHttpsErrors });
  const base = baseURL.replace(/\/+$/, "");
  const resolve = (url: unknown) =>
    typeof url === "string" && !/^https?:\/\//.test(url) ? `${base}${url}` : url;
  return new Proxy(ctx, {
    get(target, prop, receiver) {
      const value = Reflect.get(target, prop, receiver) as unknown;
      if (typeof value !== "function") return value;
      if (typeof prop === "string" && REQUEST_METHODS.has(prop)) {
        return (url: unknown, options?: unknown) =>
          (value as (u: unknown, o?: unknown) => unknown).call(target, resolve(url), options);
      }
      return (value as (...a: unknown[]) => unknown).bind(target);
    },
  });
}

// The sign-in API rate-limits per client IP, read from X-Forwarded-For (see
// apps/mckesson-onboard-bff-customer/src/app/limiter.py): e.g. 10 email checks a minute. Every
// test runs from this one machine, so without this the suite shares a single
// bucket and starts failing with "Too many attempts" as it grows.
//
// Each test gets its own stable client address instead, so it behaves like a
// separate user. Rate limiting itself stays on and can still be tested by
// sending several requests from one test.
export function clientIpFor(testId: string): string {
  const h = createHash("sha256").update(testId).digest();
  return `10.${h[0]}.${h[1]}.${h[2]! || 1}`;
}

const isLocalHost = (url: URL) => url.hostname === "localhost" || url.hostname === "127.0.0.1";
const apiPort = new URL(urls.api).port;
const webPort = new URL(urls.web).port;

// Requests that reach the customer API: straight to it, or through the web
// app's dev server, which proxies /auth/* and other API paths to it (the
// sign-in screens call e.g. http://localhost:5173/auth/signin/identify).
// The web app's own files (Vite modules, assets) are left alone.
const isApiRequest = (url: URL) => {
  if (!isLocalHost(url)) return false;
  if (url.port === apiPort) return true;
  if (url.port !== webPort) return false;
  const path = url.pathname;
  const isAppFile =
    path.startsWith("/@") ||
    path.startsWith("/src/") ||
    path.startsWith("/node_modules/") ||
    /\.[a-z0-9]+$/i.test(path);
  return !isAppFile;
};

export const test = base.extend<{
  login: LoginPage;
  activation: ActivationPage;
  recovery: RecoveryPage;
  wfConsole: WfConsolePage;
  staffQueue: StaffQueuePage;
  salesReview: SalesReviewPage;
  signIn: (who: SignInAs) => Promise<void>;
}>({
  // The customer sign-in screens: `async ({ login }) => { await login.open(); ... }`.
  login: async ({ page }, use) => {
    await use(new LoginPage(page));
  },
  // The account setup screens (/activate/...).
  activation: async ({ page }, use) => {
    await use(new ActivationPage(page));
  },
  // Signs this test's page in as a customer or staff member: `await signIn({ customer: email })`.
  // The steps are in support/auth.
  signIn: async ({ page }, use) => {
    await use((who) => signInAs(page, who));
  },
  // The forgot-password screens.
  recovery: async ({ page }, use) => {
    await use(new RecoveryPage(page));
  },
  // The staff app's Workflow Test Console (/internal/admin/console).
  wfConsole: async ({ page }, use) => {
    await use(new WfConsolePage(page));
  },
  // The staff app's case queues (/internal/dashboard/<role>).
  staffQueue: async ({ page }, use) => {
    await use(new StaffQueuePage(page));
  },
  // Sales' dashboard and "Review & release" (/internal/dashboard/bd-sales-ae, /internal/cases/<id>).
  salesReview: async ({ page }, use) => {
    await use(new SalesReviewPage(page));
  },

  // The header is added by interception, after the browser's CORS checks: a
  // header set on the page itself (extraHTTPHeaders) would make every API call
  // cross-origin "non-simple", and the API rejects that preflight.
  context: async ({ context }, use, testInfo) => {
    const ip = clientIpFor(testInfo.testId);
    await context.route(isApiRequest, (route) =>
      route.continue({ headers: { ...route.request().headers(), "x-forwarded-for": ip } }),
    );
    await use(context);
  },
});

export { expect } from "@playwright/test";
