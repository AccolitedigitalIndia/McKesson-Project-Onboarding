import { test as base } from "@playwright/test";
import { createHash } from "node:crypto";
import { urls } from "./test-data";

// The sign-in API rate-limits per client IP, read from X-Forwarded-For (see
// apps/bff-customer/src/app/limiter.py): e.g. 10 email checks a minute. Every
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

export const test = base.extend({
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
