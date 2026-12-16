import { expect, type Page } from "@playwright/test";
import type { RealCustomer } from "../customer";
import { LoginPage } from "../pages/login-page";
import { authData } from "../test-data";
import { codeIn, waitForEmail } from "../testmail";

// Customer sign-in, two ways:
//
//   mock   the local mock sign-in: the password and code come from test-data/auth.json
//   real   a customer made by createActiveCustomer (support/customer.ts) on a deployed target,
//          with real Okta: the password is the one chosen at activation, the code is read from
//          the customer's test inbox
//
// The screens themselves are in pages/login-page.ts.

/** Full mock sign-in: email, password, code. Lands signed in. */
export async function signInAsCustomer(page: Page, email: string) {
  await new LoginPage(page).signIn(email, authData.signin.password, authData.signin.code);
}

/** Email and password of a real customer, up to the emailed-code screen. Returns the time the code was asked for. */
export async function toCodeScreen(page: Page, c: RealCustomer, password = c.password) {
  return new LoginPage(page).toCodeStep(c.email, password, 60_000);
}

/** A full real sign-in: email, password, the emailed code. Lands on /home. */
export async function signInReal(page: Page, c: RealCustomer, password = c.password) {
  const at = await toCodeScreen(page, c, password);
  await new LoginPage(page).enterCode(codeIn(await waitForEmail(c.inbox, { receivedAfter: at })));
  await expect(page).toHaveURL(/\/home$/, { timeout: 30_000 });
}
