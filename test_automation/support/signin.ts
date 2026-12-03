import { expect, type Page } from "@playwright/test";
import { authData } from "./test-data";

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
