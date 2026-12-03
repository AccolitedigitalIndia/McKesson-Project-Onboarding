import { type Page } from "@playwright/test";
import { expect, test } from "../../support/fixtures";
import { enterEmail } from "../../support/signin";
import {
  authData,
  features,
  SKIP_NO_STAFF_HANDOFF,
  staffEnabled,
  urls,
} from "../../support/test-data";

// Staff login. Staff start on the customer app's shared email screen; an email
// on the staff domain (STAFF_EMAIL_DOMAINS, from test-data/auth.json) is handed
// off to the staff app (web-internal), which signs them in through bff-internal.
// With SIGNIN_GATEWAY=mock, bff-internal signs in the test staff from
// apps/bff-internal/src/app/mock_staff.json, and their groups decide the
// landing page.
//
// The hand-off tests run on every run (the staff app is stubbed). The landing
// page tests need the real staff app: run them with E2E_STAFF=true, which makes
// Playwright start web-internal and bff-internal; otherwise they skip. No
// database is needed: the landing page comes from the session's groups
// (GET /api/access). Only bff-internal's /me/access and admin data routes use
// the database, and these specs do not depend on them.

const { staff } = authData;
const STAFF_LOGIN_URL = `${urls.staffWeb}/auth/login`;

// Stands in for the staff app, so the hand-off can be checked without it.
async function stubStaffApp(page: Page) {
  await page.route(`${urls.staffWeb}/**`, (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: "<h1>Staff app (stub)</h1>" }),
  );
}

// The customer app's email step for a staff email, through to the staff app.
async function startStaffSignIn(page: Page, email: string) {
  await page.goto("/login");
  await enterEmail(page, email);
}

test.describe("staff login: hand-off from the shared email screen", () => {
  test.skip(!features.staffHandOff, SKIP_NO_STAFF_HANDOFF);

  test("a staff email shows the McKesson redirect screen", async ({ page }) => {
    await stubStaffApp(page);
    await startStaffSignIn(page, staff.admin.email);

    await expect(
      page.getByRole("heading", { name: "Redirecting you to McKesson login" }),
    ).toBeVisible();
    await expect(page.getByText("We recognized your McKesson address.")).toBeVisible();
  });

  test("a staff email is sent to the staff app's login with the email as a hint", async ({
    page,
  }) => {
    await stubStaffApp(page);
    const handOff = page.waitForRequest((req) => req.url().startsWith(STAFF_LOGIN_URL));
    await startStaffSignIn(page, staff.specialist.email);

    const url = new URL((await handOff).url());
    expect(url.searchParams.get("login_hint")).toBe(staff.specialist.email);
  });

  test("the staff domain is matched regardless of letter case", async ({ page }) => {
    await stubStaffApp(page);
    const handOff = page.waitForRequest((req) => req.url().startsWith(STAFF_LOGIN_URL));
    await startStaffSignIn(page, staff.admin.email.toUpperCase());

    const url = new URL((await handOff).url());
    expect(url.searchParams.get("login_hint")).toBe(staff.admin.email);
  });

  test("a staff email never asks for a customer password", async ({ page }) => {
    await stubStaffApp(page);
    await startStaffSignIn(page, staff.admin.email);

    await expect(page).not.toHaveURL(/\/login\/password$/);
    await expect(page.getByLabel("Password", { exact: true })).toHaveCount(0);
  });
});

test.describe("staff login: landing pages", () => {
  test.skip(!staffEnabled, "needs the staff app: set E2E_STAFF=true");

  test("an admin lands on the dashboard", async ({ page }) => {
    await startStaffSignIn(page, staff.admin.email);

    await expect(page).toHaveURL(`${urls.staffWeb}/internal/dashboard`, { timeout: 15_000 });
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByRole("link", { name: "Admin settings" })).toBeVisible();
  });

  test("an admin can open admin settings", async ({ page }) => {
    await startStaffSignIn(page, staff.admin.email);
    await expect(page).toHaveURL(`${urls.staffWeb}/internal/dashboard`, { timeout: 15_000 });

    await page.goto(`${urls.staffWeb}/internal/admin`);
    await expect(page.getByRole("heading", { name: "Admin settings" })).toBeVisible();
  });

  test("a specialist lands on the dashboard", async ({ page }) => {
    await startStaffSignIn(page, staff.specialist.email);

    await expect(page).toHaveURL(`${urls.staffWeb}/internal/dashboard`, { timeout: 15_000 });
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

  test("a specialist is denied admin settings", async ({ page }) => {
    await startStaffSignIn(page, staff.specialist.email);
    await expect(page).toHaveURL(`${urls.staffWeb}/internal/dashboard`, { timeout: 15_000 });

    await page.goto(`${urls.staffWeb}/internal/admin`);
    await expect(page).toHaveURL(`${urls.staffWeb}/access-denied`);
    await expect(
      page.getByRole("heading", { name: "You don't have access to this page" }),
    ).toBeVisible();
  });

  test("staff with access but no role land on the role-pending screen", async ({ page }) => {
    await startStaffSignIn(page, staff.pendingRole.email);

    await expect(page).toHaveURL(`${urls.staffWeb}/role-pending`, { timeout: 15_000 });
    await expect(page.getByRole("heading", { name: "Your role is being set up" })).toBeVisible();
  });

  test("staff outside the OnBoard access group land on the no-access screen", async ({ page }) => {
    await startStaffSignIn(page, staff.noAccess.email);

    await expect(page).toHaveURL(`${urls.staffWeb}/no-access`, { timeout: 15_000 });
    await expect(
      page.getByRole("heading", { name: "You don't have permission to access McKesson OnBoard" }),
    ).toBeVisible();
  });

  test("an unknown staff email lands on the sign-in failure screen", async ({ page }) => {
    await startStaffSignIn(page, staff.unknown.email);

    // The failure screen (1.10) is in the customer app, with a support reference.
    await expect(page).toHaveURL(new RegExp(`^${urls.web}/login/error\\?.*ref=`), {
      timeout: 15_000,
    });
    await expect(page.getByRole("heading", { name: "We couldn't sign you in" })).toBeVisible();
  });

  test("a signed-out visit to the staff dashboard goes back to sign in", async ({ page }) => {
    await page.goto(`${urls.staffWeb}/internal/dashboard`);
    // The staff app's sign-in entry is the customer app's shared email screen.
    await expect(page).toHaveURL(`${urls.web}/login`, { timeout: 15_000 });
  });
});
