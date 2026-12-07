import { expect, type Page } from "@playwright/test";
import { authData, urls } from "./test-data";

// The API's /auth routes as the page reaches them, with its own cookies: on a
// deployed target the API shares the web app's origin under a path (/api);
// locally the web app's dev server forwards /auth/* to the API.
function authBase(): string {
  const api = new URL(urls.api);
  return api.origin === new URL(urls.web).origin ? api.pathname.replace(/\/+$/, "") : "";
}

/** HTTP status of GET /auth/me from the page (200 signed in, 401 not). */
export async function sessionStatus(page: Page): Promise<number> {
  return page.evaluate(async (base) => {
    const res = await fetch(`${base}/auth/me`, { credentials: "include" });
    return res.status;
  }, authBase());
}

/** Signs out through the user menu (Sign out) and waits for the login screen. */
export async function signOut(page: Page) {
  await page.getByRole("button", { name: /^User menu|^Signed in as/ }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/, { timeout: 30_000 });
}

// The shared sign-in screens of the customer app (/login). Customers and staff
// both start here; staff are handed off to the staff app after the email step.

export async function enterEmail(page: Page, email: string) {
  await page.getByLabel("Email address").fill(email);
  await page.getByRole("button", { name: "Continue" }).click();
}

export async function enterPassword(page: Page, password: string) {
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Log In" }).click();
}

export async function enterCode(page: Page, code: string) {
  for (let i = 0; i < code.length; i++) {
    await page.getByLabel(`Digit ${i + 1} of 6`).fill(code[i]!);
  }
  await page.getByRole("button", { name: "Verify" }).click();
}

// Full customer sign-in (email, password, emailed code) with the mock values.
export async function signInAsCustomer(page: Page, email: string) {
  await page.goto("/login");
  await enterEmail(page, email);
  await expect(page).toHaveURL(/\/login\/password$/);
  await enterPassword(page, authData.signin.password);
  await expect(page).toHaveURL(/\/login\/verify$/);
  await enterCode(page, authData.signin.code);
}
