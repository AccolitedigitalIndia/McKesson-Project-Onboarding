import { expect, type Page } from "@playwright/test";
import { LoginPage } from "../pages/login-page";
import { urls } from "../test-data";

// Staff sign-in. Staff use the same first screen as customers: an email on the staff domain is
// handed off to the staff app (web-internal), which signs the person in through bff-internal.
// Locally that is the staff mock sign-in (GET /auth/login?login_hint=<email>), whose staff and
// roles are in apps/mckesson-onboard-bff-internal/src/app/mock/users.py. No deployed target has
// the staff app yet. Which screen a staff member lands on depends on their role.

/** Stands in for the staff app, so the hand-off can be checked without it. */
export async function stubStaffApp(page: Page) {
  await page.route(`${urls.staffWeb}/**`, (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: "<h1>Staff app (stub)</h1>" }),
  );
}

/** The customer app's email step for a staff email, through to the staff app. */
export async function startStaffSignIn(page: Page, email: string) {
  await page.goto("/login");
  await new LoginPage(page).enterEmail(email);
}

/** Signs a staff member in (local staff mock) and waits for the dashboard. */
export async function signInAsStaff(page: Page, email: string) {
  await startStaffSignIn(page, email);
  await expect(page).toHaveURL(`${urls.staffWeb}/internal/dashboard`, { timeout: 15_000 });
}
