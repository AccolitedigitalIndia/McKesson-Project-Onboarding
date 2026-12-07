import { expect, test } from "../../support/fixtures";
import { enterEmail } from "../../support/signin";
import { authData, features, SKIP_NO_MOCK_SIGNIN } from "../../support/test-data";

// Password reset (3.6 to 3.10, "Feature/password reset" #36): /forgot-password,
// /forgot-password/sent, /reset-password?token=..., /reset-password/expired.
//
// The screens that need no account run everywhere. The request and the link
// check run locally on the mock sign-in, where the reset is a link; its token
// stays in the API's memory, so the full reset (new password, "Your password
// has been updated") is not reachable from a test. Under okta_js (QA, dev)
// Okta emails a 6-digit code instead (RESET_CODE_SCREEN): not automated yet.

const { customer } = authData;

test.describe("password reset: request screen", () => {
  test("the reset screen asks for an email address", async ({ page }) => {
    await page.goto("/forgot-password");
    await expect(page.getByRole("heading", { name: "Reset your password" })).toBeVisible();
    await expect(page.getByLabel("Email address")).toBeVisible();
    await expect(page.getByRole("button", { name: "Send reset link" })).toBeVisible();
  });

  test("an invalid email is stopped on the page", async ({ page }) => {
    await page.goto("/forgot-password");
    await page.getByLabel("Email address").fill("not-an-email");
    await page.getByRole("button", { name: "Send reset link" }).click();
    await expect(page.getByText("Enter a valid email address.")).toBeVisible();
    await expect(page).toHaveURL(/\/forgot-password$/);
  });

  test("back to sign in returns to the email screen", async ({ page }) => {
    await page.goto("/forgot-password");
    await page.getByRole("button", { name: "Back to sign in" }).click();
    await expect(page).toHaveURL(/\/login$/);
  });

  test("a reset link without a token shows the expired screen", async ({ page }) => {
    await page.goto("/reset-password");
    await expect(page).toHaveURL(/\/reset-password\/expired$/, { timeout: 15_000 });
    await expect(page.getByRole("heading", { name: "This reset link has expired" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Send a new link" })).toBeVisible();
  });
});

test.describe("password reset: mock sign-in", () => {
  test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);

  test("forgot password on the password screen opens the reset screen", async ({ page }) => {
    await page.goto("/login");
    await enterEmail(page, customer.linked.email);
    await expect(page).toHaveURL(/\/login\/password$/);
    await page
      .getByRole("link", { name: "Forgot password" })
      .or(page.getByRole("button", { name: "Forgot password" }))
      .click();
    await expect(page).toHaveURL(/\/forgot-password/);
    await expect(page.getByRole("heading", { name: "Reset your password" })).toBeVisible();
  });

  test("requesting a reset shows 'Check your email' whether or not the account exists", async ({
    page,
  }) => {
    for (const email of [customer.linked.email, customer.unknown.email]) {
      await page.goto("/forgot-password");
      await page.getByLabel("Email address").fill(email);
      await page.getByRole("button", { name: "Send reset link" }).click();
      await expect(page).toHaveURL(/\/forgot-password\/sent$/, { timeout: 15_000 });
      await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
      await expect(
        page.getByText(
          "If an account matches the email you entered, we've sent a password reset link.",
        ),
      ).toBeVisible();
    }
  });

  test("an unknown reset link shows the expired screen and hides the token", async ({ page }) => {
    await page.goto("/reset-password?token=qaUnknownResetToken000000");
    await expect(page).toHaveURL(/\/reset-password\/expired$/, { timeout: 15_000 });
    await expect(page.getByRole("heading", { name: "This reset link has expired" })).toBeVisible();
    expect(page.url()).not.toContain("qaUnknownResetToken");
  });
});
