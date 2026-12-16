import { expect, type Page } from "@playwright/test";
import { urls } from "../test-data";

// The session of the signed-in user, whoever signed in and however.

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
