import { expect, test, type Page } from "@playwright/test";
import { authData } from "../../support/test-data";

// Customer login flow in the web app (VITE_AUTH_PROVIDER=okta, so the
// server-side sign-in screens are used). The API runs with
// SIGNIN_GATEWAY=mock: identities come from
// apps/bff-customer/src/app/signin/mock_identities.json, the password is
// MOCK_SIGNIN_PASSWORD and the email code is MOCK_SIGNIN_CODE (see
// playwright.config.ts). Each test gets a fresh browser context, so no
// session carries over between tests.

// Credentials come from test-data/auth.json (shared with playwright.config.ts).
const PATEL_EMAIL = authData.users.heroCustomer.email;
const PASSWORD = authData.signin.password;
const CODE = authData.signin.code;

async function enterEmail(page: Page, email: string) {
  await page.getByLabel("Email address").fill(email);
  await page.getByRole("button", { name: "Continue" }).click();
}

async function enterPassword(page: Page, password: string) {
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Log In" }).click();
}

async function enterCode(page: Page, code: string) {
  for (let i = 0; i < code.length; i++) {
    await page.getByLabel(`Digit ${i + 1} of 6`).fill(code[i]!);
  }
  await page.getByRole("button", { name: "Verify" }).click();
}

test.describe("login: email step", () => {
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
    await page.goto("/login");
    await enterEmail(page, authData.users.unknown.email);
    await expect(page.getByRole("heading", { name: "We couldn't find your account" })).toBeVisible();
  });

  test("signed-out visit to a protected page redirects to login", async ({ page }) => {
    await page.goto("/home");
    await expect(page).toHaveURL(/\/login$/);
  });
});

test.describe("login: password and code steps", () => {
  test("wrong password shows an error and stays on the password step", async ({ page }) => {
    await page.goto("/login");
    await enterEmail(page, PATEL_EMAIL);
    await expect(page).toHaveURL(/\/login\/password$/);

    await enterPassword(page, authData.signin.wrongPassword);
    await expect(
      page.getByText("That password isn't right. Try again or reset your password."),
    ).toBeVisible();
    await expect(page).toHaveURL(/\/login\/password$/);
  });

  test("wrong email code shows an error and stays on the code step", async ({ page }) => {
    await page.goto("/login");
    await enterEmail(page, PATEL_EMAIL);
    await enterPassword(page, PASSWORD);
    await expect(page).toHaveURL(/\/login\/verify$/);

    await enterCode(page, authData.signin.wrongCode);
    await expect(page.getByText("That code isn't right")).toBeVisible();
    await expect(page.getByText("Attempt 1 of 3.")).toBeVisible();
    await expect(page).toHaveURL(/\/login\/verify$/);
  });

  test("correct password and code sign the customer in", async ({ page }) => {
    await page.goto("/login");
    await enterEmail(page, PATEL_EMAIL);
    await enterPassword(page, PASSWORD);
    await enterCode(page, CODE);

    // Post-sign-in routing: /me decides where the linked customer goes.
    await expect(page).toHaveURL(/\/home$/);
  });
});
