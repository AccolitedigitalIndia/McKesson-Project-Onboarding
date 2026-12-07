import { randomBytes } from "node:crypto";
import { type Page } from "@playwright/test";
import { expect, test } from "../../support/fixtures";
import { inviteCustomer, oktaAccountState, resendInvitation } from "../../support/invitation";
import { enterCode as enterSigninCode, enterEmail, enterPassword } from "../../support/signin";
import {
  authData,
  features,
  invitationData,
  invitationSendEnabled,
  SKIP_NO_CUSTOMER_SIGNIN,
  SKIP_NO_INVITATION_SEND,
  SKIP_NO_MOCK_SIGNIN,
} from "../../support/test-data";
import {
  activationLink,
  activationToken,
  newTestmailInbox,
  SKIP_NO_TESTMAIL,
  testmailEnabled,
  waitForEmail,
  type TestmailInbox,
} from "../../support/testmail";
import { addVirtualAuthenticator } from "../../support/webauthn";

// Invitation / activation flow (/activate?token=...). Setup is three steps after
// the invitation's Log In screen: 1 create a password, 2 set up a passkey (the
// browser prompt opens by itself; "Continue without a passkey" once it is
// cancelled or the browser has none), 3 the emailed code. Then "You're all set".
//
// 1. Screens that need no account run everywhere.
// 2. "mock invitations" run locally on the mock sign-in (#38): the dev-invite-*
//    links and the shared code from test-data/auth.json. The mock keeps its
//    state in memory, so the one full activation of pending.invite runs last;
//    restart the API to run them again.
// 3. "a real invitation" runs on a deployed target with real Okta
//    (E2E_ENV=testing): it invites a new testmail.app address through the
//    invitation service, reads Okta's activation email, and activates the
//    account through OnBoard's pages. Every run creates one user in Okta and
//    the database and uses two activation emails. Needs E2E_INVITATION_SEND=true,
//    E2E_INVITATION_API_KEY and TESTMAIL_API_KEY / TESTMAIL_NAMESPACE.
//    The password is random per run and is never written anywhere.

const { invites, customer, signin } = authData;
const SKIP_PASSKEY_BUTTON = "Continue without a passkey";

async function enterCode(page: Page, code: string) {
  for (let i = 0; i < code.length; i++) {
    await page.getByLabel(`Digit ${i + 1} of 6`).fill(code[i]!);
  }
}

async function openInvitation(page: Page, token: string) {
  await page.goto(`/activate?token=${encodeURIComponent(token)}`);
  await expect(page).toHaveURL(/\/activate\/login$/, { timeout: 30_000 });
}

// Log In step -> step 1 (create a password).
async function toPasswordStep(page: Page) {
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(/\/activate\/password$/, { timeout: 30_000 });
  await expect(page.getByText("Step 1 of 3")).toBeVisible();
}

async function createPassword(page: Page, password: string, confirm = password) {
  await page.getByLabel("Create Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm Password", { exact: true }).fill(confirm);
  await page.getByRole("button", { name: "Continue" }).click();
}

// Step 2 without a passkey. A browser with no passkey device (headless
// Chromium) leaves the prompt waiting ("Waiting for your device...", Cancel);
// one that has none at all says so. Either way "Continue without a passkey".
async function skipPasskey(page: Page) {
  await expect(page).toHaveURL(/\/activate\/passkey$/, { timeout: 60_000 });
  const cancel = page.getByRole("button", { name: "Cancel" });
  const skip = page.getByRole("button", { name: SKIP_PASSKEY_BUTTON });
  await expect(cancel.or(skip)).toBeVisible({ timeout: 30_000 });
  if (await cancel.isVisible()) await cancel.click();
  await expect(skip).toBeVisible({ timeout: 30_000 });
  await skip.click();
}

// "You're all set" -> the customer portal.
async function finishOnReadyScreen(page: Page) {
  await expect(page).toHaveURL(/\/activate\/ready$/, { timeout: 30_000 });
  await expect(page.getByRole("heading", { name: "You're all set" })).toBeVisible();
  const go = page.getByRole("button", { name: "Continue to onboarding" });
  await expect(go).not.toHaveAttribute("aria-disabled", "true");
  await go.click();
  await expect(page).toHaveURL(/\/home$|\/onboarding/, { timeout: 30_000 });
}

test.describe("activation: invitation links", () => {
  test("link without a token is treated as expired", async ({ page }) => {
    await page.goto("/activate");
    await expect(page).toHaveURL(/\/activate\/expired$/);
    await expect(
      page.getByRole("heading", { name: "This invitation link has expired" }),
    ).toBeVisible();
  });

  test("an unknown token shows the expired screen", async ({ page }) => {
    test.skip(!features.customerSignin, SKIP_NO_CUSTOMER_SIGNIN);
    await page.goto("/activate?token=qaUnknownToken000000000");
    await expect(page).toHaveURL(/\/activate\/expired$/, { timeout: 30_000 });
    await expect(
      page.getByRole("heading", { name: "This invitation link has expired" }),
    ).toBeVisible();
    await expect(page.getByLabel("Work email address")).toBeVisible();
  });

  test("requesting a new invitation validates the email address", async ({ page }) => {
    await page.goto("/activate/expired");
    await page.getByLabel("Work email address").fill("not-an-email");
    await page.getByRole("button", { name: "Send me a new invitation" }).click();
    await expect(page.getByText("Enter a valid email address.")).toBeVisible();
  });
});

test.describe("activation: mock invitations", () => {
  test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);
  // pending.invite is one in-memory account: its tests share it, in order.
  test.describe.configure({ mode: "serial" });

  test("an expired invitation shows the expired screen", async ({ page }) => {
    await page.goto(`/activate?token=${invites.expired}`);
    await expect(page).toHaveURL(/\/activate\/expired$/, { timeout: 30_000 });
    await expect(
      page.getByRole("heading", { name: "This invitation link has expired" }),
    ).toBeVisible();
  });

  test("an invitation for an active account offers sign-in", async ({ page }) => {
    await page.goto(`/activate?token=${invites.existingAccount}`);
    await expect(page).toHaveURL(/\/activate\/existing$/, { timeout: 30_000 });
    await expect(
      page.getByRole("heading", { name: "We found your McKesson account" }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Sign in with my McKesson account" }),
    ).toBeVisible();
  });

  test("the invitation opens Log In with the invited email locked", async ({ page }) => {
    await openInvitation(page, invites.pending);
    const email = page.getByLabel("Email address");
    await expect(email).toHaveValue(customer.pendingInvite.email);
    await expect(email).toHaveJSProperty("readOnly", true);
    expect(page.url()).not.toContain(invites.pending);
  });

  test("a password that breaks the rules is rejected", async ({ page }) => {
    await openInvitation(page, invites.pending);
    await toPasswordStep(page);
    await createPassword(page, "short");
    await expect(
      page.getByText("Your password doesn't meet all the requirements below."),
    ).toBeVisible();
    await expect(page).toHaveURL(/\/activate\/password$/);
  });

  test("mismatched passwords are rejected", async ({ page }) => {
    await openInvitation(page, invites.pending);
    await toPasswordStep(page);
    const { newPassword } = customer.pendingInvite;
    await createPassword(page, newPassword, `${newPassword}x`);
    await expect(page.getByText("The passwords don't match.")).toBeVisible();
    await expect(page).toHaveURL(/\/activate\/password$/);
  });

  test("a cancelled passkey prompt offers to try again or continue without one", async ({
    page,
  }) => {
    await addVirtualAuthenticator(page, { userVerifies: false });
    await openInvitation(page, invites.pending);
    await toPasswordStep(page);
    await createPassword(page, customer.pendingInvite.newPassword);
    await expect(page).toHaveURL(/\/activate\/passkey$/, { timeout: 30_000 });
    await expect(page.getByText("Step 2 of 3")).toBeVisible();
    await expect(page.getByRole("button", { name: "Try again" })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByRole("button", { name: SKIP_PASSKEY_BUTTON })).toBeVisible();
  });

  test("creating a passkey moves on to the emailed code", async ({ page }) => {
    await addVirtualAuthenticator(page);
    await openInvitation(page, invites.pending);
    await toPasswordStep(page);
    await createPassword(page, customer.pendingInvite.newPassword);
    // The prompt opens by itself; the virtual authenticator approves it.
    await expect(page).toHaveURL(/\/activate\/second-step$/, { timeout: 30_000 });
    await expect(page.getByText("Step 3 of 3")).toBeVisible();
  });

  test("a wrong emailed code shows an error and stays on the code step", async ({ page }) => {
    await openInvitation(page, invites.pending);
    await toPasswordStep(page);
    await createPassword(page, customer.pendingInvite.newPassword);
    await skipPasskey(page);
    await expect(page).toHaveURL(/\/activate\/second-step$/, { timeout: 30_000 });
    await enterCode(page, signin.wrongCode);
    await page.getByRole("button", { name: "Verify and finish" }).click();
    await expect(page.getByText("That code isn't right")).toBeVisible();
    await expect(page.getByText("Attempt 1 of 3.")).toBeVisible();
    await expect(page).toHaveURL(/\/activate\/second-step$/);
  });

  // Last: it uses up the invitation until the API restarts.
  test("activating with a password and the emailed code, then signing in", async ({ page }) => {
    test.setTimeout(90_000);
    const { email, newPassword } = customer.pendingInvite;
    await openInvitation(page, invites.pending);
    await toPasswordStep(page);
    await createPassword(page, newPassword);
    await skipPasskey(page);
    await expect(page).toHaveURL(/\/activate\/second-step$/, { timeout: 30_000 });
    await enterCode(page, signin.code);
    await page.getByRole("button", { name: "Verify and finish" }).click();
    await finishOnReadyScreen(page);

    // The used link no longer starts a setup.
    await page.context().clearCookies();
    await page.goto(`/activate?token=${invites.pending}`);
    await expect(page).not.toHaveURL(/\/activate\/(login|password)$/, { timeout: 30_000 });

    // The new password and a code sign her in.
    await page.goto("/login");
    await enterEmail(page, email);
    await expect(page).toHaveURL(/\/login\/(password|method)$/, { timeout: 30_000 });
    await enterPassword(page, newPassword);
    await expect(page).toHaveURL(/\/login\/verify$/);
    await enterSigninCode(page, signin.code);
    await expect(page).toHaveURL(/\/home$/, { timeout: 30_000 });
  });
});

test.describe("activation: a real invitation", () => {
  test.skip(!features.customerSignin, SKIP_NO_CUSTOMER_SIGNIN);
  test.skip(!invitationSendEnabled, SKIP_NO_INVITATION_SEND);
  test.skip(!testmailEnabled, SKIP_NO_TESTMAIL);
  // One person through the whole flow, in order. A retry would invite again.
  test.describe.configure({ mode: "serial", retries: 0 });

  let inbox: TestmailInbox;
  let firstToken = "";
  let token = "";
  // Meets Okta's default policy (upper, lower, digit, symbol, 8+). Per run, never stored.
  const password = `Qa-${randomBytes(6).toString("hex")}-Zz9!`;

  test.beforeAll(async () => {
    test.setTimeout(240_000);
    inbox = newTestmailInbox(invitationData.activationEmailPrefix);
    const invitedAt = new Date(Date.now() - 5_000);
    await inviteCustomer(inbox.email, invitationData.activationTenantCode);
    firstToken = activationToken(
      activationLink(await waitForEmail(inbox, { receivedAfter: invitedAt })),
    );
    // A re-send makes Okta issue a new link and retire the first one.
    const resentAt = new Date();
    await resendInvitation(inbox.email);
    token = activationToken(activationLink(await waitForEmail(inbox, { receivedAfter: resentAt })));
    expect(token).not.toBe(firstToken);
  });

  test("an earlier invitation link stops working once a new one is sent", async ({ page }) => {
    await page.goto(`/activate?token=${encodeURIComponent(firstToken)}`);
    await expect(page).toHaveURL(/\/activate\/expired$/, { timeout: 30_000 });
    await expect(
      page.getByRole("heading", { name: "This invitation link has expired" }),
    ).toBeVisible();
  });

  // Okta's own record, read through the invitation service (MPL-344 TC-AC1-17,
  // TC-AC2-02): opening an old link must not activate the account.
  test("Okta still holds the account as PROVISIONED before setup", async () => {
    const state = await oktaAccountState(inbox.email);
    expect(state.httpStatus).toBe(200);
    expect(state.status).toBe("PROVISIONED");
    expect(state.passwordChanged ?? null).toBeNull();
  });

  test("the invitation opens Log In with the invited email locked, and hides the token", async ({
    page,
  }) => {
    await openInvitation(page, token);
    const email = page.getByLabel("Email address");
    await expect(email).toHaveValue(inbox.email);
    await expect(email).toHaveJSProperty("readOnly", true);
    expect(page.url()).not.toContain(token);
  });

  test("a password that breaks the rules is rejected", async ({ page }) => {
    await openInvitation(page, token);
    await toPasswordStep(page);
    await createPassword(page, "short");
    await expect(
      page.getByText("Your password doesn't meet all the requirements below."),
    ).toBeVisible();
    await expect(page).toHaveURL(/\/activate\/password$/);
  });

  test("mismatched passwords are rejected", async ({ page }) => {
    await openInvitation(page, token);
    await toPasswordStep(page);
    await createPassword(page, password, `${password}x`);
    await expect(page.getByText("The passwords don't match.")).toBeVisible();
    await expect(page).toHaveURL(/\/activate\/password$/);
  });

  test("activating with a password signs the customer in", async ({ page }) => {
    test.setTimeout(180_000);
    await openInvitation(page, token);
    await toPasswordStep(page);
    const passwordSetAt = new Date();
    await createPassword(page, password);
    await skipPasskey(page);
    // An org that asks for the emailed code shows step 3; QA goes straight to
    // "You're all set" (it counts the invitation email as the proof, MPL347-D2).
    await expect(page).toHaveURL(/\/activate\/(second-step|ready)$/, { timeout: 60_000 });
    if (page.url().endsWith("/activate/second-step")) {
      const mail = await waitForEmail(inbox, { receivedAfter: passwordSetAt });
      await enterCode(page, `${mail.subject} ${mail.text ?? ""}`.match(/\b(\d{6})\b/)![1]!);
      await page.getByRole("button", { name: "Verify and finish" }).click();
    }
    // Wait for "You're all set" before leaving: OnBoard marks the account
    // active only when setup completes (MPL347-D9).
    await finishOnReadyScreen(page);
  });

  test("the invitation link stops working once the account is active", async ({ page }) => {
    await page.goto(`/activate?token=${encodeURIComponent(token)}`);
    await expect(page).toHaveURL(/\/activate\/(expired|existing)$/, { timeout: 30_000 });
  });

  test("Okta shows the account ACTIVE, with the password set, once setup finishes", async () => {
    await expect
      .poll(async () => (await oktaAccountState(inbox.email)).status, { timeout: 30_000 })
      .toBe("ACTIVE");
    expect((await oktaAccountState(inbox.email)).passwordChanged).toBeTruthy();
  });

  test("a wrong password at sign-in shows an error and stays on the password step", async ({
    page,
  }) => {
    await page.goto("/login");
    await enterEmail(page, inbox.email);
    await expect(page).toHaveURL(/\/login\/password$/, { timeout: 60_000 });
    await enterPassword(page, `${password}-wrong`);
    await expect(
      page.getByText("That password isn't right. Try again or reset your password."),
    ).toBeVisible({ timeout: 30_000 });
    await expect(page).toHaveURL(/\/login\/password$/);
  });

  test("the new customer can sign in with the password they set", async ({ page }) => {
    test.setTimeout(180_000);
    await page.goto("/login");
    await enterEmail(page, inbox.email);
    await expect(page).toHaveURL(/\/login\/password$/, { timeout: 60_000 });
    const signedInAt = new Date();
    await enterPassword(page, password); // one attempt only: repeated failures lock the account
    await expect(page).toHaveURL(/\/login\/verify$/, { timeout: 30_000 });
    const mail = await waitForEmail(inbox, { receivedAfter: signedInAt });
    await enterSigninCode(page, `${mail.subject} ${mail.text ?? ""}`.match(/\b(\d{6})\b/)![1]!);
    await expect(page).toHaveURL(/\/home$/, { timeout: 30_000 });
  });
});

test.describe("activation: guarded routes", () => {
  test("the ready screen needs a signed-in user", async ({ page }) => {
    await page.goto("/activate/ready");
    // The redirect waits on the app's session check, which is slower under load.
    await expect(page).toHaveURL(/\/login$/, { timeout: 15_000 });
  });
});
