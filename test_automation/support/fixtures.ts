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

// Requests to the customer API, whichever host name the web app uses for it.
const apiPort = new URL(urls.api).port;
const isApiRequest = (url: URL) =>
  url.port === apiPort && (url.hostname === "localhost" || url.hostname === "127.0.0.1");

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
