import { expect, test } from "../../support/fixtures";
import {
  PASSWORD_USERS,
  passwordLoginEnabled,
  SKIP_NO_PASSWORD_LOGIN,
} from "../../support/auth";
import { urls } from "../../support/test-data";

// TEMPORARY: checks the staff sign-in bypass (support/auth/password.ts) the other staff specs rely on
// while Okta cannot be used for staff. It is a check of the test tooling, not a test of ADR-0009's
// password sign-in (that is not automated, by decision). Delete it with the bypass.
//
// Needs E2E_PASSWORD_LOGIN=true and the E2E_PW_STAFF_* settings; on QA the staff app is
// https://mck.staging-bounteous.com.

test.describe("staff sign-in bypass (temporary)", () => {
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  // One sign-in at a time: the routes have a per-client request limit.
  test.describe.configure({ mode: "serial" });

  for (const role of PASSWORD_USERS) {
    test(`the ${role} password user signs in and lands on a staff page`, async ({ page, signIn }) => {
      await signIn({ passwordUser: role });
      const landed = new URL(page.url());
      expect(landed.origin).toBe(new URL(urls.staffWeb).origin);
      expect(landed.pathname, "a role with no permissions lands on /role-pending").not.toBe("/role-pending");
      expect(landed.pathname).toMatch(/^\/internal\//);
    });
  }

  test("the admin password user lands on the admin settings page", async ({ page, signIn }) => {
    await signIn({ passwordUser: "admin" });
    await expect(page).toHaveURL(`${urls.staffWeb}/internal/admin`);
    await expect(page.getByRole("heading", { name: "Admin settings" })).toBeVisible();
  });
});
