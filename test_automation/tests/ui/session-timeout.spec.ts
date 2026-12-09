import { request, type Browser, type Page } from "@playwright/test";
import { expect, test } from "../../support/fixtures";
import { enterCode, enterEmail, enterPassword } from "../../support/signin";
import {
  authData,
  environment,
  features,
  sessionIdleSeconds as IDLE,
  sessionWarningSeconds as WARN,
  SKIP_NO_MOCK_SIGNIN,
  SKIP_NO_SLOW,
  slowEnabled,
  urls,
} from "../../support/test-data";

// Session timeout (MPL-347 E5-02 AC5) on the local mock sign-in, in real time:
// the API runs with SESSION_IDLE_SECONDS / SESSION_WARNING_SECONDS from
// E2E_SESSION_IDLE_SECONDS / E2E_SESSION_WARNING_SECONDS (default 300 / 60).
// Opt-in (E2E_SLOW=true): it takes about two idle periods plus a minute
// (~11 minutes with the defaults). All sessions run at the same time, each in
// its own browser, as one test with a step per case. Changing the two values
// and restarting the API is TC-E502-043 (no code change).

const WARNING = "Your session is about to expire";
const SIGNED_OUT = "You've been signed out";
const { customer, signin } = authData;

const secs = (t0: number) => Math.round((Date.now() - t0) / 1000);

async function signedInBrowser(browser: Browser, email: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto("/login");
  await enterEmail(page, email);
  await enterPassword(page, signin.password);
  await expect(page).toHaveURL(/\/login\/verify$/);
  await enterCode(page, signin.code);
  await expect(page).toHaveURL(/\/home$|\/no-access$/, { timeout: 20_000 });
  return { context, page, t0: Date.now() };
}

/** Seconds after t0 when `heading` appears (or the signed-out screen opens); null if not by `limit`. */
async function whenShown(page: Page, heading: string, t0: number, limit: number) {
  while (secs(t0) <= limit) {
    if (heading === SIGNED_OUT && /\/login\/signed-out/.test(page.url())) return secs(t0);
    if (
      await page
        .getByRole("heading", { name: heading })
        .isVisible()
        .catch(() => false)
    )
      return secs(t0);
    await page.waitForTimeout(2000);
  }
  return null;
}

/** /auth/me, /auth/session and /auth/session/extend with a copied cookie. */
async function withCopiedCookie(cookie: string) {
  const api = await request.newContext({
    baseURL: urls.api,
    extraHTTPHeaders: { Cookie: cookie, Origin: urls.web },
  });
  const statuses = [
    (await api.get("/auth/me")).status(),
    (await api.get("/auth/session")).status(),
    (await api.post("/auth/session/extend")).status(),
  ];
  await api.dispose();
  return statuses;
}
const cookieOf = async (page: Page) =>
  (await page.context().cookies()).map((c) => `${c.name}=${c.value}`).join("; ");

test.describe("session timeout (mock, real time)", () => {
  test.skip(!slowEnabled, SKIP_NO_SLOW);
  test.skip(!features.mockSignin || !environment.startServers, SKIP_NO_MOCK_SIGNIN);
  test.setTimeout((IDLE * 2 + 180) * 1000);

  test(`[MPL347-TC-39, 40, 42, 44, 45, 61, 71] idle ${IDLE}s / warning ${WARN}s: warning, expiry, stay signed in, sign out, copied cookie, two tabs`, async ({
    browser,
  }) => {
    const warnAt = IDLE - WARN;
    const [a, b, c, d, e] = await Promise.all([
      signedInBrowser(browser, customer.linked.email), // A: TC-E502-039 / 044
      signedInBrowser(browser, customer.linked.email), // B: TC-E502-040 / 061
      signedInBrowser(browser, customer.unlinked.email), // C: TC-E502-071
      signedInBrowser(browser, customer.unlinked.email), // D: TC-E502-042
      signedInBrowser(browser, customer.linked.email), // E: TC-E502-045
    ]);
    const background: number[] = [];
    a.page.on("request", (r) => {
      if (["fetch", "xhr"].includes(r.resourceType())) background.push(secs(a.t0));
    });
    const cCookie = await cookieOf(c.page);
    const dCookie = await cookieOf(d.page);
    await d.page.close(); // D: left without signing out

    const [ra, rb, rc, rd, re] = await Promise.all([
      (async () => {
        const early = await whenShown(a.page, WARNING, a.t0, warnAt - 10);
        const warning = await whenShown(a.page, WARNING, a.t0, IDLE + 10);
        const out = await whenShown(a.page, SIGNED_OUT, a.t0, IDLE + 40);
        return { early, warning, out };
      })(),
      (async () => {
        const warning = await whenShown(b.page, WARNING, b.t0, IDLE + 10);
        const focused = await b.page.evaluate(
          () => document.activeElement?.textContent?.trim() ?? "",
        );
        const status = await b.page.locator('[role="status"]').allInnerTexts();
        await b.page.keyboard.press("Enter"); // Stay logged in, by keyboard
        await expect(b.page.getByRole("heading", { name: WARNING })).toBeHidden({
          timeout: 15_000,
        });
        const stayedAt = secs(b.t0);
        const next = await whenShown(b.page, WARNING, b.t0, stayedAt + IDLE + 10);
        await b.page
          .getByRole("button", { name: "Stay logged in" })
          .click()
          .catch(() => {});
        return { warning, focused, status, stayedAt, next };
      })(),
      (async () => {
        await whenShown(c.page, WARNING, c.t0, IDLE + 10);
        await c.page.getByRole("button", { name: "Sign out" }).last().click();
        await expect(c.page).toHaveURL(/\/login/, { timeout: 15_000 });
        return { copied: await withCopiedCookie(cCookie) };
      })(),
      (async () => {
        await new Promise((r) => setTimeout(r, (IDLE + 40) * 1000));
        return { copied: await withCopiedCookie(dCookie) };
      })(),
      (async () => {
        const tabB = await e.context.newPage();
        await tabB.goto("/home");
        while (secs(e.t0) < IDLE + 60) {
          await tabB.waitForTimeout(45_000);
          await tabB.reload(); // work in tab B only
        }
        const tabAOk =
          /\/home$/.test(e.page.url()) &&
          !(await e.page.getByRole("heading", { name: WARNING }).isVisible());
        const idleFrom = secs(e.t0);
        const [outA, outB] = await Promise.all([
          whenShown(e.page, SIGNED_OUT, e.t0, idleFrom + IDLE + 40),
          whenShown(tabB, SIGNED_OUT, e.t0, idleFrom + IDLE + 40),
        ]);
        return { tabAOk, idleFrom, outA, outB };
      })(),
    ]);

    await test.step("[TC-E502-039] no warning early; warning at the warning time; signed out at the limit", async () => {
      expect(ra.early).toBeNull();
      expect(ra.warning).toBeGreaterThanOrEqual(warnAt - 5);
      expect(ra.warning).toBeLessThanOrEqual(warnAt + 15);
      expect(ra.out).toBeGreaterThanOrEqual(IDLE - 5);
      expect(ra.out).toBeLessThanOrEqual(IDLE + 30);
    });
    await test.step("[TC-E502-044] background calls do not keep an idle session alive", async () => {
      expect(background.length).toBeGreaterThan(0);
      expect(ra.out).not.toBeNull();
    });
    await test.step("[TC-E502-061] the warning takes focus, announces the time left, and Enter keeps the session", async () => {
      expect(rb.focused).toBe("Stay logged in");
      expect(rb.status.join(" ")).toMatch(/second|minute/);
    });
    await test.step("[TC-E502-040] Stay logged in restarts the timer", async () => {
      expect(rb.next).not.toBeNull();
      expect(rb.next! - rb.stayedAt).toBeGreaterThanOrEqual(warnAt - 10);
    });
    await test.step("[TC-E502-071] Sign out on the warning ends the session at once", async () => {
      expect(rc.copied).toEqual([401, 401, 401]);
    });
    await test.step("[TC-E502-042] the server refuses an expired session's cookie", async () => {
      expect(rd.copied).toEqual([401, 401, 401]);
    });
    await test.step("[TC-E502-045] work in one tab keeps the other alive; both expire together", async () => {
      expect(re.tabAOk).toBe(true);
      expect(re.outA).not.toBeNull();
      expect(re.outB).not.toBeNull();
      expect(Math.abs(re.outA! - re.outB!)).toBeLessThanOrEqual(10);
    });
    for (const x of [a, b, c, d, e]) await x.context.close().catch(() => {});
  });
});
