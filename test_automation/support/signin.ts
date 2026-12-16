import { type Page } from "@playwright/test";
import { LoginPage } from "./pages/login-page";

// The shared sign-in screens of the customer app (/login) are in pages/login-page.ts, and the whole
// sign-in (customer, staff, real or mock) and the session helpers are in support/auth. The functions
// below stay for specs that have not moved to the page object or to signInAs yet; they only call them.

export async function enterEmail(page: Page, email: string) {
  await new LoginPage(page).enterEmail(email);
}

export async function enterPassword(page: Page, password: string) {
  await new LoginPage(page).enterPassword(password);
}

export async function enterCode(page: Page, code: string) {
  await new LoginPage(page).enterCode(code);
}

export { sessionStatus, signOut, signInAsCustomer } from "./auth";
