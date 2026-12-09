import { expect, test } from "../../support/fixtures";
import { enterCode, enterEmail, enterPassword, sessionStatus, signOut } from "../../support/signin";
import { authData, features, SKIP_NO_MOCK_SIGNIN } from "../../support/test-data";

// Lockout (MPL-347 E5-02 AC6) on the local mock sign-in, which locks a user at
// the fifth wrong password (MOCK_SIGNIN_LOCKOUT_THRESHOLD, default 5). On QA
// the Okta policy never locks (MPL-1016); see activation.spec.ts.
//
// The mock keeps the lock in memory: the account used here stays locked until
// the API restarts (Playwright starts a fresh one; a reused dev server keeps
// it). It uses the spare mock customer demo@example.com, which no other UI
// spec signs in with. Test case ids in brackets.

const { customer, signin } = authData;
const LOCKED_USER = "locked.user@example.com"; // locked from the start (mock users.py)
const LOCK_EMAIL = customer.apiDemo.email;
const LOCKED = "Your account is temporarily locked";

test.describe("sign-in lockout (mock)", () => {
  test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);
  test.describe.configure({ mode: "serial" });

  // [TC-E502-048] Four failures do not lock.
  test("[MPL347-TC-48] four wrong passwords do not lock the account", async ({ page }) => {
    await page.goto("/login");
    await enterEmail(page, LOCK_EMAIL);
    await expect(page, "restart the API: the spare account is already locked").toHaveURL(
      /\/login\/password$/,
    );
    for (let i = 1; i <= 4; i++) {
      await enterPassword(page, `${signin.wrongPassword}${i}`);
      await expect(page.getByText("That password isn't right.", { exact: false })).toBeVisible();
    }
    await enterPassword(page, signin.password);
    await expect(page).toHaveURL(/\/login\/verify$/);
    await enterCode(page, signin.code);
    await expect(page).toHaveURL(/\/home$/);
    await signOut(page);
  });

  // [TC-E502-049] The fifth failure locks and shows the unlock path.
  test("[MPL347-TC-49] the fifth wrong password locks the account and shows how to unlock", async ({
    page,
  }) => {
    await page.goto("/login");
    await enterEmail(page, LOCK_EMAIL);
    await expect(page).toHaveURL(/\/login\/password$/);
    for (let i = 1; i <= 5; i++) {
      await enterPassword(page, `${signin.wrongPassword}${i}`);
      if (i < 5)
        await expect(page.getByText("That password isn't right.", { exact: false })).toBeVisible();
    }
    await expect(page.getByRole("heading", { name: LOCKED })).toBeVisible({ timeout: 15_000 });
    await expect(
      page
        .getByRole("link", { name: "Reset your password" })
        .or(page.getByRole("button", { name: "Reset your password" })),
    ).toBeVisible();
    await expect(page.getByText("Contact support")).toBeVisible();
  });

  // [TC-E502-050, 073] Locked: told at the email step, no password, no session.
  test("[MPL347-TC-50, 73] a locked account is told at the email step and gets no session", async ({
    page,
  }) => {
    await page.goto("/login");
    await enterEmail(page, LOCK_EMAIL);
    await expect(page.getByRole("heading", { name: LOCKED })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByLabel("Password", { exact: true })).toHaveCount(0);
    expect(await sessionStatus(page)).toBe(401);
  });
});

test.describe("sign-in lockout: the locked screen (mock)", () => {
  test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);

  // [TC-E502-073]
  test("[MPL347-TC-73] a user locked in Okta sees the locked message at the email step", async ({
    page,
  }) => {
    await page.goto("/login");
    await enterEmail(page, LOCKED_USER);
    await expect(page.getByRole("heading", { name: LOCKED })).toBeVisible({ timeout: 15_000 });
  });

  // [TC-E502-074] Reset works; Contact support waits for a contact (OI-17).
  test("[MPL347-TC-74] Reset your password on the locked screen opens the reset screen", async ({
    page,
  }) => {
    await page.goto("/login");
    await enterEmail(page, LOCKED_USER);
    await expect(page.getByRole("heading", { name: LOCKED })).toBeVisible({ timeout: 15_000 });
    await page
      .getByRole("link", { name: "Reset your password" })
      .or(page.getByRole("button", { name: "Reset your password" }))
      .click();
    await expect(page.getByRole("heading", { name: "Reset your password" })).toBeVisible();
  });

  test.fixme("Contact support on the locked screen reaches support (OI-17: no contact yet)", async () => {});
});
