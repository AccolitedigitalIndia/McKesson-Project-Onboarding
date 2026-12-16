import { knownDefect } from "../../support/known-defect";
import { type Page } from "@playwright/test";
import { expect, test } from "../../support/fixtures";
import {
  authData,
  features,
  signinV2,
  SKIP_NO_CUSTOMER_SIGNIN,
  SKIP_NO_MOCK_SIGNIN,
  SKIP_NO_STAFF_HANDOFF,
  urls,
} from "../../support/test-data";

// The shared email step of /login (MPL-347 E5-02 AC1/AC2; MPL-339 AC6-06):
// format checks on the page, look-alike staff domains, double submit, back
// and refresh, and an address Okta does not know. Complements
// signin-password-code.spec.ts and staff-login.spec.ts. Test case ids in brackets.

const { customer, staff } = authData;
const STAFF_HOST = new URL(urls.staffWeb).host;
const INVALID_EMAIL = "Enter a valid email address.";
const NOT_FOUND = "We couldn't find your account";

// Stands in for the staff app, so a hand-off never needs it running.
async function stubStaffApp(page: Page) {
  await page.route(`${urls.staffWeb}/**`, (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: "<h1>Staff app (stub)</h1>" }),
  );
}

test.describe("sign-in email step: checked on the page", () => {
  // [TC-E502-016] Nothing leaves the page: no sign-in request is sent.
  const invalid = [
    "amit.patel",
    "@patelophthalmology.example",
    "amit patel@patelophthalmology.example",
    "amit.patel@",
    `${"a".repeat(243)}@example.com`, // 255 characters
  ];
  for (const value of invalid) {
    test(`[MPL347-TC-16] an invalid address is stopped on the page: ${value.length > 40 ? "255 characters" : value}`, async ({
      page,
    login,
  }) => {
      const signinCalls: string[] = [];
      page.on("request", (r) => {
        if (/\/auth\/signin\/|okta\.com/.test(r.url())) signinCalls.push(r.url());
      });
      await page.goto("/login");
      await login.emailField.fill(value);
      await login.continueButton.click();
      await expect(page.getByText(INVALID_EMAIL)).toBeVisible();
      await expect(page).toHaveURL(/\/login$/);
      const field = login.emailField;
      await expect(field).toHaveAttribute("aria-invalid", "true");
      await expect(field).toHaveAttribute("aria-describedby", /.+/);
      expect(signinCalls).toEqual([]);
    });
  }

  // Nothing is typed: Continue shows the message and no sign-in step starts.
  test("continue with an empty email shows a validation error", async ({ page, login }) => {
    await page.goto("/login");
    await login.continueButton.click();

    await expect(page.getByText(INVALID_EMAIL)).toBeVisible();
    await expect(page).toHaveURL(/\/login$/);
    await expect(login.emailField).toHaveValue("");
  });

  test("a signed-out visit to a protected page redirects to login", async ({ page }) => {
    await page.goto("/home");
    await expect(page).toHaveURL(/\/login$/);
  });

  // [TC-E502-001] One page for staff and customers: no choice to make first.
  test("[MPL347-TC-1] the page has one email field and Continue, with no staff or customer choice", async ({
    page,
    login,
  }) => {
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "Log In" })).toBeVisible();
    await expect(login.emailField).toHaveAttribute("autocomplete", "username");
    await expect(login.continueButton).toBeVisible();
    await expect(page.getByRole("radio")).toHaveCount(0);
    await expect(page.getByRole("button")).toHaveText(["Continue"]);
  });
});

test.describe("sign-in email step: routing", () => {
  test.skip(!features.customerSignin, SKIP_NO_CUSTOMER_SIGNIN);

  // [TC-E502-014] None is handed off to McKesson sign-in; each is a customer
  // address that is not in Okta.
  for (const email of [
    `asha.rao@${staff.emailDomain}.evil.example`,
    `asha.rao@evil${staff.emailDomain}`,
    `${staff.emailDomain}@evil.example`,
  ]) {
    test(`[MPL347-TC-14] a look-alike staff domain is treated as a customer: ${email}`, async ({
      page,
    login,
  }) => {
      let handedOff = false;
      page.on("request", (r) => {
        if (r.isNavigationRequest() && r.url().includes(STAFF_HOST)) handedOff = true;
      });
      await page.goto("/login");
      await login.enterEmail(email);
      await expect(page.getByRole("heading", { name: NOT_FOUND })).toBeVisible({ timeout: 30_000 });
      await expect(page).toHaveURL(/\/login$/);
      expect(handedOff).toBe(false);
    });
  }

  // [MPL-339 AC6-06] A reserved domain (.invalid) stays on the sign-in page with a message, not the
  // error page. Dev's 9 Dec fix (MPL-1002) shows "Enter a valid email address." next to the field;
  // the not-found screen is also fine. Fails until the target runs that build (E2E_SIGNIN_V2).
  test("[MPL339-AC6-06] [MPL347-TC-16] an address on a reserved domain gets a message on the sign-in page, not the error page", async ({
    page,
    login,
  }) => {
    knownDefect(
      "MPL-1002",
      "MPL-1002 (MPL339-D13): shows /login/error until dev's 9 Dec web build is deployed",
      !signinV2,
    );
    await page.goto("/login");
    await login.enterEmail("qa-not-a-user@example.invalid");
    await expect(
      page.getByText(new RegExp(`${NOT_FOUND}|Enter a valid email address`)),
    ).toBeVisible({
      timeout: 15_000,
    });
    await expect(page).toHaveURL(/\/login$/);
  });
});

test.describe("sign-in email step: mock sign-in", () => {
  test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);

  // [TC-E502-004] One identify request, the password screen opens once.
  test("[MPL347-TC-4] Continue cannot be submitted twice", async ({ page, login }) => {
    const identify: string[] = [];
    page.on("request", (r) => {
      if (r.method() === "POST" && r.url().endsWith("/auth/signin/identify"))
        identify.push(r.url());
    });
    await page.goto("/login");
    await login.emailField.fill(customer.linked.email);
    await login.continueButton.dblclick();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/login\/password$/);
    await page.waitForTimeout(1000);
    expect(identify).toHaveLength(1);
  });

  // [TC-E502-069] The error keeps her on /login; a corrected address goes on.
  test("[MPL339-AC6-06] [MPL347-TC-69] an unknown address can be corrected on the same screen", async ({
    page,
    login,
  }) => {
    await page.goto("/login");
    await login.enterEmail(customer.unknown.email);
    await expect(page.getByRole("heading", { name: NOT_FOUND })).toBeVisible();
    await expect(page.getByText("We couldn't log you in with that email address.")).toBeVisible();
    await expect(page).toHaveURL(/\/login$/);
    await login.emailField.fill(customer.linked.email);
    await login.continueButton.click();
    await expect(page).toHaveURL(/\/login\/password$/);
  });

  // [TC-E502-009] A staff address gets no password or code screen on OnBoard: it goes straight to
  // the staff sign-in.
  test("[MPL347-TC-9] a staff address is handed off to the staff sign-in, with no password screen", async ({
    page,
    login,
  }) => {
    test.skip(!features.staffHandOff, SKIP_NO_STAFF_HANDOFF);
    await stubStaffApp(page);
    const seen: string[] = [];
    page.on("framenavigated", (f) => {
      if (f === page.mainFrame()) seen.push(new URL(f.url()).pathname);
    });
    await page.goto("/login");
    await login.enterEmail(staff.admin.email);
    await expect(page).toHaveURL(new RegExp(STAFF_HOST.replace(".", "\\.")), { timeout: 30_000 });
    expect(seen.some((p) => p.startsWith("/login/password") || p.startsWith("/login/verify"))).toBe(false);
  });

  // [TC-E502-012] An address at a free provider is a customer: the password step or "not found",
  // never the staff sign-in and never a refusal for the provider.
  test("[MPL347-TC-12] a free-provider address is treated as a customer", async ({ page, login }) => {
    let handedOff = false;
    page.on("request", (r) => {
      if (r.isNavigationRequest() && r.url().includes(STAFF_HOST)) handedOff = true;
    });
    await page.goto("/login");
    await login.enterEmail("harborpeds.office@gmail.com");
    await expect(
      page.getByRole("heading", { name: NOT_FOUND }).or(page.getByLabel("Password")),
    ).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(INVALID_EMAIL)).toHaveCount(0);
    expect(handedOff).toBe(false);
  });

  // [TC-E502-013] The staff domain match ignores letter case and surrounding spaces.
  test("[MPL347-TC-13] the staff domain match ignores letter case and spaces", async ({ page, login }) => {
    test.skip(!features.staffHandOff, SKIP_NO_STAFF_HANDOFF);
    await stubStaffApp(page);
    await page.goto("/login");
    await login.enterEmail(` ${staff.admin.email.toUpperCase()} `);
    await expect(page).toHaveURL(new RegExp(STAFF_HOST.replace(".", "\\.")), { timeout: 30_000 });
  });

  // [TC-E502-021] Back from the hand-off leaves a usable page; a refresh on
  // the password screen keeps a working screen.
  test("[MPL347-TC-21] back from the staff hand-off and a refresh on the password screen leave a working page", async ({
    page,
    login,
  }) => {
    test.skip(!features.staffHandOff, SKIP_NO_STAFF_HANDOFF);
    await stubStaffApp(page);
    await page.goto("/login");
    await login.enterEmail(staff.admin.email);
    await expect(page).toHaveURL(new RegExp(STAFF_HOST.replace(".", "\\.")), { timeout: 30_000 });
    await page.goBack();
    await expect(login.emailField).toBeVisible({ timeout: 30_000 });
    await login.enterEmail(customer.linked.email);
    await expect(page).toHaveURL(/\/login\/password$/);
    await page.reload();
    await expect(page).toHaveURL(/\/login(\/password)?$/);
    await expect(page.getByRole("heading").first()).toBeVisible();
    await expect(page).not.toHaveURL(/\/login\/error/);
  });
});
