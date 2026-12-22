import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { expect, type Page } from "@playwright/test";
import { config } from "../config";
import { environment, urls } from "../test-data";

// TEMPORARY sign-in bypass for staff, while Okta cannot be used for them (the QA Okta org's limits).
// Remove this file, the `passwordUser` option of signInAs and the E2E_PW_* settings once staff sign
// in through Okta again.
//
// Staff sign in with an email and a password on the staff app's /login/ba page (ADR-0009: local, dev
// and QA only; the server answers 404 anywhere else). The users already exist with their password
// (PWLOGIN_0004 users, or users who chose theirs once on /login/ba); this never sets a password.
// It fills in the real page, as a person would: the routes accept same-origin calls only.
//
//   await signInAs(page, { passwordUser: "admin" });   // or "specialist", "teamlead"
//
// After the first sign-in of a role the session cookies are kept in .auth/ (git-ignored) and reused
// while the session is still accepted, so a run does not sign in again for every test.
//
// Settings (test_automation/.env): E2E_PASSWORD_LOGIN=true, E2E_PW_STAFF_PASSWORD and
// E2E_PW_STAFF_SPECIALIST / _TEAMLEAD / _ADMIN (the emails). Never printed.

export type PasswordUser = keyof typeof config.passwordLogin.staff;
export const PASSWORD_USERS = Object.keys(config.passwordLogin.staff) as PasswordUser[];

const ALLOWED_ENVIRONMENTS = ["local", "testing", "dev"];

export const passwordLoginEnabled =
  config.passwordLogin.enabled &&
  !!config.passwordLogin.password &&
  ALLOWED_ENVIRONMENTS.includes(environment.name);

export const SKIP_NO_PASSWORD_LOGIN =
  "needs the temporary staff password sign-in: set E2E_PASSWORD_LOGIN=true, E2E_PW_STAFF_PASSWORD and the E2E_PW_STAFF_* emails (local, dev or QA only)";

/** The email of the password user for `role`; throws when it is not set. */
export function passwordUserEmail(role: PasswordUser): string {
  const email = config.passwordLogin.staff[role];
  if (!email) throw new Error(`E2E_PW_STAFF_${role.toUpperCase()} is not set (test_automation/.env)`);
  return email;
}

/** The shared password, except the Sales user's own when E2E_PW_STAFF_SALES_PASSWORD is set. */
function passwordOf(role: PasswordUser): string {
  return (role === "sales" && config.passwordLogin.salesPassword) || config.passwordLogin.password;
}

const SESSION_MAX_AGE_MS = 20 * 60_000;
const sessionFile = (role: PasswordUser) =>
  `.auth/staff-${role}-${new URL(urls.staffWeb).hostname.replace(/[^a-z0-9.-]/gi, "_")}.json`;

/** Where a signed-in staff member ends up: their landing page, or the role-pending screen. */
const LANDED = /\/internal\/|\/role-pending$/;

async function landedSignedIn(page: Page, timeout: number): Promise<boolean> {
  try {
    await page.waitForURL((u) => u.origin === new URL(urls.staffWeb).origin && LANDED.test(u.pathname), {
      timeout,
    });
    return true;
  } catch {
    return false;
  }
}

/** Reuses a kept session of `role` if the staff app still accepts it. */
async function reuseSession(page: Page, role: PasswordUser): Promise<boolean> {
  const file = sessionFile(role);
  if (!existsSync(file) || Date.now() - statSync(file).mtimeMs > SESSION_MAX_AGE_MS) return false;
  const { cookies } = JSON.parse(readFileSync(file, "utf8")) as {
    cookies: Parameters<ReturnType<Page["context"]>["addCookies"]>[0];
  };
  await page.context().addCookies(cookies);
  await page.goto(`${urls.staffWeb}/`);
  return landedSignedIn(page, 20_000);
}

/** Signs in on /login/ba with the email and password; fails clearly on every other outcome. */
async function signInOnPage(page: Page, role: PasswordUser): Promise<void> {
  const email = passwordUserEmail(role);
  await page.goto(`${urls.staffWeb}/login/ba`);
  await expect(page.getByRole("heading", { name: "Sign in with email and password" })).toBeVisible({
    timeout: 30_000,
  });
  await page.getByLabel("Email address").fill(email);
  await page.getByRole("button", { name: "Continue" }).click();

  const password = page.getByLabel("Password", { exact: true });
  const problem = page.locator("#ba-no-account, #ba-error");
  const setup = page.getByRole("heading", { name: "Choose your password" });
  await expect(password.or(problem).or(setup)).toBeVisible({ timeout: 30_000 });
  if (await setup.isVisible()) {
    throw new Error(
      `the ${role} password user has no password yet: choose it once by hand on ${urls.staffWeb}/login/ba`,
    );
  }
  if (await problem.isVisible()) {
    throw new Error(`the ${role} password user cannot sign in: "${(await problem.innerText()).trim()}"`);
  }

  // Not locator.fill(): its step ("Fill "<value>"") would put the password in the reports (Allure
  // records every step). Set the value the way typing does, so React sees it, with no value in the step.
  await password.evaluate((el, value) => {
    const input = el as HTMLInputElement;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, passwordOf(role));
  await page.getByRole("button", { name: "Sign in" }).click();
  const error = page.locator("#ba-error");
  let landed = await landedSignedIn(page, 45_000);
  if (!landed && !(await error.isVisible())) {
    // Signed in, but the app's own redirect from / to the role's landing page did not finish (a slow
    // deployed target): open the app once more, as a person would.
    await page.goto(`${urls.staffWeb}/`);
    landed = await landedSignedIn(page, 30_000);
  }
  if (!landed) {
    const why = (await error.isVisible()) ? `"${(await error.innerText()).trim()}"` : `at ${new URL(page.url()).pathname}`;
    throw new Error(`the ${role} password user was not signed in: ${why}`);
  }
}

/**
 * Signs the staff password user `role` in on the staff app and waits until they land
 * (/internal/... or /role-pending). Keeps the session for the next call in this run.
 */
export async function signInWithPassword(page: Page, role: PasswordUser): Promise<void> {
  if (!passwordLoginEnabled) throw new Error(SKIP_NO_PASSWORD_LOGIN);
  if (await reuseSession(page, role)) return;
  await page.context().clearCookies();
  await signInOnPage(page, role);
  mkdirSync(".auth", { recursive: true });
  const { cookies } = await page.context().storageState();
  const staffHost = new URL(urls.staffWeb).hostname;
  writeFileSync(
    sessionFile(role),
    JSON.stringify({ cookies: cookies.filter((c) => staffHost.endsWith(c.domain.replace(/^\./, ""))) }),
    { mode: 0o600 },
  );
}
