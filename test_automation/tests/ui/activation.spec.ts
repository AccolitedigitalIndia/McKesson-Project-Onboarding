import { type Page } from "@playwright/test";
import { expect, test } from "../../support/fixtures";
import { authData, features, SKIP_NO_MOCK_SIGNIN } from "../../support/test-data";
import { addVirtualAuthenticator } from "../../support/webauthn";

// Invitation / activation flow (/activate?token=...). The API runs with
// SIGNIN_GATEWAY=mock, so the invite tokens come from
// apps/bff-customer/src/app/signin/mock_identities.json and the emailed code
// is MOCK_SIGNIN_CODE (see playwright.config.ts).
//
// NOTE: completing activation changes the mock user from PENDING to ACTIVE in
// the API's memory, so the pending token only works until then. Restart the
// API (or don't reuse a running one) to run the pending-account tests again;
// they skip themselves when the account was already activated.
//
// On a deployed target (E2E_ENV=testing) the dev-invite-* tokens do not exist,
// so only the tests that need no invitation run there.

const PENDING_TOKEN = authData.invites.pending;
const EXPIRED_TOKEN = authData.invites.expired;
const EXISTING_TOKEN = authData.invites.existingAccount;
const PENDING_EMAIL = authData.customer.pendingInvite.email;
const NEW_PASSWORD = authData.customer.pendingInvite.newPassword;
const CODE = authData.signin.code;
const WRONG_CODE = authData.signin.wrongCode;

const CONTINUE_AFTER_METHOD = /^Continue( with password)?$/;

async function enterCode(page: Page, code: string) {
  for (let i = 0; i < code.length; i++) {
    await page.getByLabel(`Digit ${i + 1} of 6`).fill(code[i]!);
  }
}

// Opens the invitation link and reports whether the invited Log In screen
// appeared (false once the account has been activated by an earlier run).
async function openPendingInvite(page: Page): Promise<boolean> {
  await page.goto(`/activate?token=${PENDING_TOKEN}`);
  return page
    .waitForURL(/\/activate\/login$/, { timeout: 5000 })
    .then(() => true)
    .catch(() => false);
}

// Log In -> method choice -> passkey. Passkey is preselected ("Recommended")
// when the browser supports passkeys.
async function choosePasskey(page: Page) {
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(/\/activate\/method$/);
  const passkey = page.getByRole("radio", { name: /Passkey/ });
  await expect(passkey).toBeChecked();
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await expect(page).toHaveURL(/\/activate\/passkey$/);
}

async function choosePassword(page: Page) {
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(/\/activate\/method$/);
  await page.getByRole("radio", { name: /Password/ }).check();
  await page.getByRole("button", { name: CONTINUE_AFTER_METHOD }).click();
  await expect(page).toHaveURL(/\/activate\/password$/);
}

test.describe("activation: invitation links", () => {
  test("expired invitation shows the expired screen", async ({ page }) => {
    test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);
    await page.goto(`/activate?token=${EXPIRED_TOKEN}`);
    await expect(page).toHaveURL(/\/activate\/expired$/);
    await expect(
      page.getByRole("heading", { name: "This invitation link has expired" }),
    ).toBeVisible();
    await expect(page.getByLabel("Work email address")).toBeVisible();
  });

  test("link without a token is treated as expired", async ({ page }) => {
    await page.goto("/activate");
    await expect(page).toHaveURL(/\/activate\/expired$/);
    await expect(
      page.getByRole("heading", { name: "This invitation link has expired" }),
    ).toBeVisible();
  });

  test("requesting a new invitation validates the email address", async ({ page }) => {
    await page.goto("/activate/expired");
    await page.getByLabel("Work email address").fill("not-an-email");
    await page.getByRole("button", { name: "Send me a new invitation" }).click();
    await expect(page.getByText("Enter a valid email address.")).toBeVisible();
  });

  test("invitation for an already active account offers sign in", async ({ page }) => {
    test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);
    await page.goto(`/activate?token=${EXISTING_TOKEN}`);
    await expect(page).toHaveURL(/\/activate\/existing$/);
    await expect(
      page.getByRole("heading", { name: "We found your McKesson account" }),
    ).toBeVisible();

    await page.getByRole("button", { name: "Sign in with my McKesson account" }).click();
    await expect(page).toHaveURL(/\/login$/);
  });

  test("the token is removed from the address bar", async ({ page }) => {
    test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);
    await page.goto(`/activate?token=${EXISTING_TOKEN}`);
    await expect(page).toHaveURL(/\/activate\/existing$/);
    expect(page.url()).not.toContain(EXISTING_TOKEN);
  });
});

test.describe("activation: pending account (password and passkey paths)", () => {
  // These share one mock user (and its server-side attempt), so they must not
  // run in parallel. The passkey tests stop before the code is accepted, so the
  // account stays pending for the final password activation.
  test.describe.configure({ mode: "serial" });
  test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);

  test("a password that breaks the rules is rejected", async ({ page }) => {
    test.skip(!(await openPendingInvite(page)), "pending account already activated");
    await choosePassword(page);

    await page.getByLabel("Create Password", { exact: true }).fill("short");
    await page.getByLabel("Confirm Password", { exact: true }).fill("short");
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(
      page.getByText("Your password doesn't meet all the requirements below."),
    ).toBeVisible();
    await expect(page).toHaveURL(/\/activate\/password$/);
  });

  test("mismatched passwords are rejected", async ({ page }) => {
    test.skip(!(await openPendingInvite(page)), "pending account already activated");
    await choosePassword(page);

    await page.getByLabel("Create Password", { exact: true }).fill(NEW_PASSWORD);
    await page.getByLabel("Confirm Password", { exact: true }).fill(`${NEW_PASSWORD}x`);
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.getByText("The passwords don't match.")).toBeVisible();
    await expect(page).toHaveURL(/\/activate\/password$/);
  });

  test("wrong emailed code shows an error and stays on the code step", async ({ page }) => {
    test.skip(!(await openPendingInvite(page)), "pending account already activated");
    await choosePassword(page);
    await page.getByLabel("Create Password", { exact: true }).fill(NEW_PASSWORD);
    await page.getByLabel("Confirm Password", { exact: true }).fill(NEW_PASSWORD);
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page).toHaveURL(/\/activate\/second-step$/);

    await enterCode(page, WRONG_CODE);
    await page.getByRole("button", { name: "Verify and finish" }).click();
    await expect(page.getByText("That code isn't right")).toBeVisible();
    await expect(page.getByText("Attempt 1 of 3.")).toBeVisible();
    await expect(page).toHaveURL(/\/activate\/second-step$/);
  });

  test("creating a passkey moves on to the emailed code", async ({ page }) => {
    await addVirtualAuthenticator(page);
    test.skip(!(await openPendingInvite(page)), "pending account already activated");
    await choosePasskey(page);

    // The virtual authenticator answers the browser prompt; the code comes next.
    await expect(page).toHaveURL(/\/activate\/second-step$/, { timeout: 15_000 });
    await expect(page.getByRole("heading", { name: "Verify it's you" })).toBeVisible();
    await expect(page.getByText("finish setting up your account")).toBeVisible();
  });

  test("a wrong code after creating a passkey shows an error", async ({ page }) => {
    await addVirtualAuthenticator(page);
    test.skip(!(await openPendingInvite(page)), "pending account already activated");
    await choosePasskey(page);
    await expect(page).toHaveURL(/\/activate\/second-step$/, { timeout: 15_000 });

    await enterCode(page, WRONG_CODE);
    await page.getByRole("button", { name: "Verify and finish" }).click();
    await expect(page.getByText("That code isn't right")).toBeVisible();
    await expect(page.getByText("Attempt 1 of 3.")).toBeVisible();
  });

  test("a cancelled passkey prompt offers to try again or choose another method", async ({
    page,
  }) => {
    await addVirtualAuthenticator(page, { userVerifies: false });
    test.skip(!(await openPendingInvite(page)), "pending account already activated");
    await choosePasskey(page);

    await expect(page.getByText("The passkey request was cancelled or timed out.")).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();

    await page.getByRole("button", { name: "Choose a different method" }).click();
    await expect(page).toHaveURL(/\/activate\/method$/);
    await expect(page.getByRole("heading", { name: "Choose how you'll sign in" })).toBeVisible();
  });

  // Keep last: it activates the pending account (see the note at the top).
  test("activates a pending account with a password and an emailed code", async ({ page }) => {
    test.skip(!(await openPendingInvite(page)), "pending account already activated");

    // Log In screen with the invited email filled in and locked.
    const email = page.getByLabel("Email address");
    await expect(email).toHaveValue(PENDING_EMAIL);
    await expect(email).toHaveJSProperty("readOnly", true);

    await expect(page).toHaveURL(/\/activate\/login$/);
    await page.getByRole("button", { name: "Continue" }).click();

    await expect(page).toHaveURL(/\/activate\/method$/);
    await expect(page.getByRole("heading", { name: "Choose how you'll sign in" })).toBeVisible();
    await page.getByRole("radio", { name: /Password/ }).check();
    await page.getByRole("button", { name: CONTINUE_AFTER_METHOD }).click();

    await expect(page).toHaveURL(/\/activate\/password$/);
    await expect(page.getByRole("heading", { name: "Create your password" })).toBeVisible();
    await page.getByLabel("Create Password", { exact: true }).fill(NEW_PASSWORD);
    await page.getByLabel("Confirm Password", { exact: true }).fill(NEW_PASSWORD);
    await page.getByRole("button", { name: "Continue" }).click();

    await expect(page).toHaveURL(/\/activate\/second-step$/);
    await expect(page.getByRole("heading", { name: "Set up a second step" })).toBeVisible();
    await enterCode(page, CODE);
    await page.getByRole("button", { name: "Verify and finish" }).click();

    // The account is active and the user is signed in.
    await expect(page).toHaveURL(/\/activate\/ready$/);
    await expect(page.getByRole("heading", { name: "You're all set" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Continue to onboarding" })).toBeVisible();
  });
});

test.describe("activation: guarded routes", () => {
  test("the ready screen needs a signed-in user", async ({ page }) => {
    await page.goto("/activate/ready");
    // The redirect waits on the app's session check, which is slower under load.
    await expect(page).toHaveURL(/\/login$/, { timeout: 15_000 });
  });
});
