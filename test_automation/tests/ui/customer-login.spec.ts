import { expect, test } from "../../support/fixtures";
import { enterCode, enterEmail, enterPassword, signInAsCustomer } from "../../support/signin";
import {
  authData,
  features,
  SKIP_NO_CUSTOMER_SIGNIN,
  SKIP_NO_MOCK_SIGNIN,
} from "../../support/test-data";

// Customer login in the web app. Each test gets a fresh browser context.
//
// Sign-in goes through Okta; the apps' mock sign-in was removed (MPL-351).
// Locally there is no identity provider, so only the screens that need none
// run (the email form, validation, redirects). On QA (E2E_ENV=testing) the
// unknown-email screen runs too. The password, code and landing tests still
// use the old mock accounts and skip until they are rewritten for real Okta
// users.

const { customer, signin } = authData;

test.describe("customer login: email step", () => {
  test("login screen asks for an email address", async ({ page }) => {
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "Log In" })).toBeVisible();
    await expect(page.getByLabel("Email address")).toBeVisible();
    await expect(page.getByRole("button", { name: "Continue" })).toBeVisible();
  });

  test("continue with an empty email shows a validation error", async ({ page }) => {
    await page.goto("/login");
    await page.getByRole("button", { name: "Continue" }).click();

    await expect(page.getByText("Enter a valid email address.")).toBeVisible();
    // No sign-in step starts: the customer stays on the email screen.
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByLabel("Email address")).toHaveValue("");
  });

  test("unknown email shows the account-not-found screen", async ({ page }) => {
    test.skip(!features.customerSignin, SKIP_NO_CUSTOMER_SIGNIN);
    await page.goto("/login");
    await enterEmail(page, customer.unknown.email);
    await expect(
      page.getByRole("heading", { name: "We couldn't find your account" }),
    ).toBeVisible();
  });

  test("signed-out visit to a protected page redirects to login", async ({ page }) => {
    await page.goto("/home");
    await expect(page).toHaveURL(/\/login$/);
  });
});

test.describe("customer login: password and code steps", () => {
  test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);

  test("wrong password shows an error and stays on the password step", async ({ page }) => {
    await page.goto("/login");
    await enterEmail(page, customer.linked.email);
    await expect(page).toHaveURL(/\/login\/password$/);

    await enterPassword(page, signin.wrongPassword);
    await expect(
      page.getByText("That password isn't right. Try again or reset your password."),
    ).toBeVisible();
    await expect(page).toHaveURL(/\/login\/password$/);
  });

  test("wrong email code shows an error and stays on the code step", async ({ page }) => {
    await page.goto("/login");
    await enterEmail(page, customer.linked.email);
    await enterPassword(page, signin.password);
    await expect(page).toHaveURL(/\/login\/verify$/);

    await enterCode(page, signin.wrongCode);
    await expect(page.getByText("That code isn't right")).toBeVisible();
    await expect(page.getByText("Attempt 1 of 3.")).toBeVisible();
    await expect(page).toHaveURL(/\/login\/verify$/);
  });
});

test.describe("customer login: landing pages", () => {
  test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);

  test("a customer linked to an account lands on home", async ({ page }) => {
    await signInAsCustomer(page, customer.linked.email);
    // Post-sign-in routing: /me decides where the customer goes.
    await expect(page).toHaveURL(/\/home$/);
  });

  test("a customer with no linked account lands on the no-access screen", async ({ page }) => {
    await signInAsCustomer(page, customer.unlinked.email);

    await expect(page).toHaveURL(/\/no-access$/);
    await expect(page.getByRole("heading", { name: "No customer account linked" })).toBeVisible();
    await expect(page.getByText(`${customer.unlinked.email} is not linked`)).toBeVisible();
    await expect(page.getByRole("button", { name: "Check again" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  });

  test("signing out from the no-access screen returns to login", async ({ page }) => {
    await signInAsCustomer(page, customer.unlinked.email);
    await expect(page).toHaveURL(/\/no-access$/);

    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login/);
  });
});
