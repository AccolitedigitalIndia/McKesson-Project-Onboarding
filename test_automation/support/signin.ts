import { expect, type Page } from "@playwright/test";
import { LoginPage } from "./pages/login-page";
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

// The shared sign-in screens of the customer app (/login) are in pages/login-page.ts. The functions
// below stay for specs that have not moved to the page object yet; they only call it.

export async function enterEmail(page: Page, email: string) {
  await new LoginPage(page).enterEmail(email);
}

export async function enterPassword(page: Page, password: string) {
  await new LoginPage(page).enterPassword(password);
}

export async function enterCode(page: Page, code: string) {
  await new LoginPage(page).enterCode(code);
}

// Full customer sign-in (email, password, emailed code) with the mock values.
export async function signInAsCustomer(page: Page, email: string) {
  await new LoginPage(page).signIn(email, authData.signin.password, authData.signin.code);
}
