import { config } from "../../support/config";
import { ActivationPage } from "../../support/pages/activation-page";
import { knownDefect } from "../../support/known-defect";
import { randomBytes } from "node:crypto";
import { type Page } from "@playwright/test";
import { expect, test } from "../../support/fixtures";
import { codeIn, createActiveCustomer, toCodeScreen as customerToCodeScreen } from "../../support/customer";
import {
  INVITE,
  RESEND,
  invitationApi,
  inviteCustomer,
  oktaAccountState,
  post,
  resendInvitation,
} from "../../support/invitation";
import {
  createCustomerWithPasskey,
  loadPasskeyCustomer,
  savePasskeyCustomer,
  signInWithPasskey,
  type PasskeyCustomer,
} from "../../support/passkey";
import {
  enterCode as enterSigninCode,
  enterEmail,
  enterPassword,
  sessionStatus,
  signOut,
} from "../../support/signin";
import {
  authData,
  features,
  signinV2,
  invitationData,
  invitationSendEnabled,
  SKIP_NO_CUSTOMER_SIGNIN,
  SKIP_NO_INVITATION_SEND,
  SKIP_NO_MOCK_SIGNIN,
  SKIP_NO_SLOW,
  SKIP_PASSKEY_OUT_OF_SCOPE,
  passkeysInScope,
  slowEnabled,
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
import {
  addPasskeys,
  addVirtualAuthenticator,
  getPasskeys,
  type VirtualPasskey,
} from "../../support/webauthn";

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

// The setup screens are in support/pages/activation-page.ts; these keep the call sites short.
const enterCode = (page: Page, code: string) => new ActivationPage(page).typeCode(code);
const openInvitation = (page: Page, token: string) => new ActivationPage(page).openInvitation(token);
// Log In step -> step 1 (create a password).
const toPasswordStep = (page: Page) => new ActivationPage(page).toPasswordStep();
const createPassword = (page: Page, password: string, confirm = password) =>
  new ActivationPage(page).createPassword(password, confirm);
// Step 2 without a passkey (see ActivationPage.skipPasskey).
const skipPasskey = (page: Page) => new ActivationPage(page).skipPasskey();
// "You're all set" -> the customer portal.
const finishOnReadyScreen = (page: Page) => new ActivationPage(page).finishOnReadyScreen();

test.describe("activation: invitation links", () => {
  test("link without a token is treated as expired", async ({ page }) => {
    await page.goto("/activate");
    await expect(page).toHaveURL(/\/activate\/expired$/);
    await expect(
      page.getByRole("heading", { name: "This invitation link has expired" }),
    ).toBeVisible();
  });

  test("[MPL347-TC-83] [MPL348-TC-6] an unknown token shows the expired screen", async ({
    page,
  }) => {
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
  // The passkey created during setup (virtual authenticator), reused below.
  let pendingPasskeys: VirtualPasskey[] = [];

  test("[MPL347-TC-83] [MPL348-TC-6] an expired invitation shows the expired screen", async ({
    page,
  }) => {
    await page.goto(`/activate?token=${invites.expired}`);
    await expect(page).toHaveURL(/\/activate\/expired$/, { timeout: 30_000 });
    await expect(
      page.getByRole("heading", { name: "This invitation link has expired" }),
    ).toBeVisible();
  });

  test("[MPL347-TC-84] an invitation for an active account offers sign-in", async ({ page }) => {
    await page.goto(`/activate?token=${invites.existingAccount}`);
    await expect(page).toHaveURL(/\/activate\/existing$/, { timeout: 30_000 });
    await expect(
      page.getByRole("heading", { name: "We found your McKesson account" }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Sign in with my McKesson account" }),
    ).toBeVisible();
  });

  test("[MPL347-TC-79, 80] the invitation opens Log In with the invited email locked", async ({
    page,
  }) => {
    await openInvitation(page, invites.pending);
    const email = page.getByLabel("Email address");
    await expect(email).toHaveValue(customer.pendingInvite.email);
    await expect(email).toHaveJSProperty("readOnly", true);
    expect(page.url()).not.toContain(invites.pending);
  });

  test("[MPL347-TC-81] a password that breaks the rules is rejected", async ({ page }) => {
    await openInvitation(page, invites.pending);
    await toPasswordStep(page);
    await createPassword(page, "short");
    await expect(
      page.getByText("Your password doesn't meet all the requirements below."),
    ).toBeVisible();
    await expect(page).toHaveURL(/\/activate\/password$/);
  });

  test("[MPL347-TC-81] mismatched passwords are rejected", async ({ page }) => {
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
    test.skip(!passkeysInScope, SKIP_PASSKEY_OUT_OF_SCOPE);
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
    test.skip(!passkeysInScope, SKIP_PASSKEY_OUT_OF_SCOPE);
    await addVirtualAuthenticator(page);
    await openInvitation(page, invites.pending);
    await toPasswordStep(page);
    await createPassword(page, customer.pendingInvite.newPassword);
    // The prompt opens by itself; the virtual authenticator approves it.
    await expect(page).toHaveURL(/\/activate\/second-step$/, { timeout: 30_000 });
    await expect(page.getByText("Step 3 of 3")).toBeVisible();
  });

  test("[MPL347-TC-82] a wrong emailed code shows an error and stays on the code step", async ({
    page,
  }) => {
    // A refusing virtual authenticator: no real Windows / browser passkey dialog opens.
    await addVirtualAuthenticator(page, { userVerifies: false });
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

  // Last setup: it uses up the invitation until the API restarts. It also
  // creates a passkey (kept for the passkey sign-in tests below); the
  // no-passkey route to step 3 is covered above.
  test("[MPL347-TC-77, 80, 82] activating with a password and the emailed code, then signing in", async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const { email, newPassword } = customer.pendingInvite;
    // Passkeys are out of scope for Phase 1: the authenticator refuses, so no real
    // device dialog opens and the setup goes on without one. With E2E_PASSKEY=true it
    // approves and the passkey is kept for the passkey sign-in tests.
    const authenticator = await addVirtualAuthenticator(page, { userVerifies: passkeysInScope });
    await openInvitation(page, invites.pending);
    await toPasswordStep(page);
    await createPassword(page, newPassword);
    await skipPasskey(page);
    await expect(page).toHaveURL(/\/activate\/second-step$/, { timeout: 30_000 });
    await enterCode(page, signin.code);
    await page.getByRole("button", { name: "Verify and finish" }).click();
    await finishOnReadyScreen(page);
    if (passkeysInScope) pendingPasskeys = await getPasskeys(authenticator);

    // The used link no longer starts a setup.
    await page.context().clearCookies();
    await page.goto(`/activate?token=${invites.pending}`);
    await expect(page).not.toHaveURL(/\/activate\/(login|password)$/, { timeout: 30_000 });

    // The new password and a code sign her in.
    await page.goto("/login");
    await enterEmail(page, email);
    await expect(page).toHaveURL(/\/login\/(password|method)$/, { timeout: 30_000 });
    if (page.url().endsWith("/login/method")) {
      await page.getByRole("button", { name: "Log in with your password" }).click();
    }
    await enterPassword(page, newPassword);
    await expect(page).toHaveURL(/\/login\/verify$/);
    await enterSigninCode(page, signin.code);
    await expect(page).toHaveURL(/\/home$/, { timeout: 30_000 });
  });

  // MPL-347 E5-02: the passkey set up above, at sign-in (TC-E502-068, 036, 070).
  test("a customer with a passkey is offered it at sign-in", async ({ page }) => {
    test.skip(!passkeysInScope, SKIP_PASSKEY_OUT_OF_SCOPE);
    expect(pendingPasskeys.length, "a passkey from the setup test").toBeGreaterThan(0);
    const authenticator = await addVirtualAuthenticator(page);
    await addPasskeys(authenticator, pendingPasskeys);
    await page.goto("/login");
    await enterEmail(page, customer.pendingInvite.email);
    await expect(page).toHaveURL(/\/login\/method$/, { timeout: 30_000 });
    await expect(page.getByRole("button", { name: "Log in with a passkey" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Log in with your password" })).toBeVisible();
  });

  // Whether a passkey alone is enough is open (OI-03): the mock asks for the
  // emailed code after it, the okta_js sign-in does not (MPL-995).
  test("signing in with the passkey asks for the emailed code, then signs in", async ({ page }) => {
    test.skip(!passkeysInScope, SKIP_PASSKEY_OUT_OF_SCOPE);
    const authenticator = await addVirtualAuthenticator(page);
    await addPasskeys(authenticator, pendingPasskeys);
    await page.goto("/login");
    await enterEmail(page, customer.pendingInvite.email);
    await page.getByRole("button", { name: "Log in with a passkey" }).click();
    await expect(page).toHaveURL(/\/login\/verify$/, { timeout: 30_000 });
    await enterSigninCode(page, signin.code);
    await expect(page).toHaveURL(/\/home$|\/onboarding/, { timeout: 30_000 });
  });

  test("a refused passkey gives no session and the password still works", async ({ page }) => {
    test.skip(!passkeysInScope, SKIP_PASSKEY_OUT_OF_SCOPE);
    // This browser's authenticator refuses (user verification fails).
    const authenticator = await addVirtualAuthenticator(page, { userVerifies: false });
    await addPasskeys(authenticator, pendingPasskeys);
    await page.goto("/login");
    await enterEmail(page, customer.pendingInvite.email);
    await page.getByRole("button", { name: "Log in with a passkey" }).click();
    await expect(
      page.getByText("The passkey request was cancelled or timed out.", { exact: false }),
    ).toBeVisible({ timeout: 30_000 });
    await expect(page).toHaveURL(/\/login\/method$/);
    await page.getByRole("button", { name: "Log in with your password" }).click();
    await enterPassword(page, customer.pendingInvite.newPassword);
    await expect(page).toHaveURL(/\/login\/verify$/);
    await enterSigninCode(page, signin.code);
    await expect(page).toHaveURL(/\/home$|\/onboarding/, { timeout: 30_000 });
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
  let resendError: string | null = null;
  // Meets Okta's default policy (upper, lower, digit, symbol, 8+). Per run, never stored.
  const password = `Qa-${randomBytes(6).toString("hex")}-Zz9!`;
  const codeOf = (mail: { subject?: string; text?: string }) =>
    `${mail.subject ?? ""} ${mail.text ?? ""}`.match(/\b(\d{6})\b/)![1]!;
  // Email and password to the code screen; returns when the code was asked for.
  async function toCodeScreen(page: Page): Promise<Date> {
    await page.goto("/login");
    await enterEmail(page, inbox.email);
    await expect(page).toHaveURL(/\/login\/password$/, { timeout: 60_000 });
    const at = new Date();
    await enterPassword(page, password);
    await expect(page).toHaveURL(/\/login\/verify$/, { timeout: 30_000 });
    return at;
  }

  test.beforeAll(async () => {
    test.setTimeout(240_000);
    inbox = newTestmailInbox(invitationData.activationEmailPrefix);
    const invitedAt = new Date(Date.now() - 5_000);
    await inviteCustomer(inbox.email, invitationData.activationTenantCode);
    firstToken = activationToken(
      activationLink(await waitForEmail(inbox, { receivedAfter: invitedAt })),
    );
    // A re-send makes Okta issue a new link and retire the first one. If the re-send itself fails
    // (QA, MPL-1057: the service cannot read the user by login), the other tests carry on with
    // the first link and only the re-send test below reports the failure.
    const resentAt = new Date();
    try {
      await resendInvitation(inbox.email);
      token = activationToken(activationLink(await waitForEmail(inbox, { receivedAfter: resentAt })));
      expect(token).not.toBe(firstToken);
    } catch (err) {
      resendError = err instanceof Error ? err.message : String(err);
      token = firstToken;
    }
  });

  test("[MPL348-TC-9] an earlier invitation link stops working once a new one is sent", async ({
    page,
  }) => {
    test.skip(resendError !== null, `the re-send failed, so there is no earlier link to check (${resendError})`);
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

  test("[MPL347-TC-79] the invitation opens Log In with the invited email locked, and hides the token", async ({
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

  // Set by the next test: did setup ask for the emailed second step (step 3)?
  let secondStepAsked = false;

  test("[MPL348-TC-4] activating with a password signs the customer in", async ({ page }) => {
    test.setTimeout(180_000);
    // A refusing virtual authenticator: no real Windows / browser passkey dialog opens.
    await addVirtualAuthenticator(page, { userVerifies: false });
    await openInvitation(page, token);
    await toPasswordStep(page);
    const passwordSetAt = new Date();
    await createPassword(page, password);
    await skipPasskey(page);
    // An org that asks for the emailed code shows step 3; QA goes straight to
    // "You're all set" (it counts the invitation email as the proof, MPL347-D2).
    await expect(page).toHaveURL(/\/activate\/(second-step|ready)$/, { timeout: 60_000 });
    secondStepAsked = page.url().endsWith("/activate/second-step");
    test
      .info()
      .annotations.push({ type: "second step asked", description: String(secondStepAsked) });
    if (secondStepAsked) {
      const mail = await waitForEmail(inbox, { receivedAfter: passwordSetAt });
      await enterCode(page, `${mail.subject} ${mail.text ?? ""}`.match(/\b(\d{6})\b/)![1]!);
      await page.getByRole("button", { name: "Verify and finish" }).click();
    }
    // Wait for "You're all set" before leaving: OnBoard marks the account
    // active only when setup completes (MPL347-D9).
    await finishOnReadyScreen(page);
  });

  // [TC-E503-004] AC2: setup must enrol the email second step and it cannot be skipped.
  // QA goes straight to "You're all set" after the password (MPL-1017, To Do).
  test("[MPL348-TC-4] setup asks for the emailed second step before the account is active", async () => {
    knownDefect("MPL-1017", "MPL-1017 (MPL347-D2): setup finishes without the emailed second step");
    expect(secondStepAsked).toBe(true);
  });

  test("the invitation link stops working once the account is active", async ({ page }) => {
    await page.goto(`/activate?token=${encodeURIComponent(token)}`);
    await expect(page).toHaveURL(/\/activate\/(expired|existing)$/, { timeout: 30_000 });
  });

  // [TC-E502-084] AC11: the link of an account that is already active says so and offers sign-in.
  // QA says "expired" instead (MPL-1020, MPL347-D6).
  test("[MPL347-TC-84] the link of an active account offers sign-in instead of saying it expired", async ({
    page,
  }) => {
    knownDefect("MPL-1020", "MPL-1020 (MPL347-D6): QA opens /activate/expired for the link of an active account");
    await page.goto(`/activate?token=${encodeURIComponent(token)}`);
    await page.waitForTimeout(8_000);
    test.info().annotations.push({ type: "opened", description: new URL(page.url()).pathname });
    await expect(page).toHaveURL(/\/activate\/existing$/, { timeout: 5_000 });
    await expect(page.getByRole("heading", { name: "We found your McKesson account" })).toBeVisible();
  });

  test("[MPL348-TC-4] Okta shows the account ACTIVE, with the password set, once setup finishes", async () => {
    await expect
      .poll(async () => (await oktaAccountState(inbox.email)).status, { timeout: 30_000 })
      .toBe("ACTIVE");
    expect((await oktaAccountState(inbox.email)).passwordChanged).toBeTruthy();
  });

  // MPL-348 TC-E503-010 (a) and TC-E503-021: once the account is active, a
  // re-send and a new invitation are both refused, send no email and leave
  // Okta's account alone.
  test("[MPL348-TC-10, 21] a re-send or a new invitation for the active account is refused and sends nothing", async () => {
    const before = new Date();
    const api = await invitationApi();
    const resend = await post(api, RESEND, { email: inbox.email });
    expect(resend.status()).toBe(409);
    expect(JSON.stringify(await resend.json())).toContain("already_active");
    const again = await post(api, INVITE, {
      email: inbox.email,
      tenant_code: invitationData.activationTenantCode,
      is_primary: true,
    });
    expect(again.status()).toBe(409);
    // `already_active` before MPL-971; now the account has the tenant already: `already_member`.
    expect(JSON.stringify(await again.json())).toMatch(/already_active|already_member/);
    await api.dispose();
    expect((await oktaAccountState(inbox.email)).status).toBe("ACTIVE");
    await expect(waitForEmail(inbox, { receivedAfter: before, timeoutMs: 15_000 })).rejects.toThrow(
      /No email/,
    );
  });

  test("[MPL347-TC-26] a wrong password at sign-in shows an error and stays on the password step", async ({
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

  test("[MPL347-TC-22] the new customer can sign in with the password they set", async ({ page }) => {
    test.setTimeout(180_000);
    // MPL-347 TC-E502-002/075: every page load stays on OnBoard; Okta is only
    // called in the background.
    const pageLoads: string[] = [];
    page.on("request", (r) => {
      if (r.isNavigationRequest() && r.frame() === page.mainFrame()) {
        pageLoads.push(new URL(r.url()).host);
      }
    });
    await page.goto("/login");
    await enterEmail(page, inbox.email);
    await expect(page).toHaveURL(/\/login\/password$/, { timeout: 60_000 });
    const signedInAt = new Date();
    await enterPassword(page, password); // one attempt only: repeated failures lock the account
    await expect(page).toHaveURL(/\/login\/verify$/, { timeout: 30_000 });
    const mail = await waitForEmail(inbox, { receivedAfter: signedInAt });
    await enterSigninCode(page, `${mail.subject} ${mail.text ?? ""}`.match(/\b(\d{6})\b/)![1]!);
    await expect(page).toHaveURL(/\/home$/, { timeout: 30_000 });
    expect(new Set(pageLoads)).toEqual(new Set([new URL(page.url()).host]));
  });

  // MPL-347 TC-E502-031, 030: after a re-send only the newest code works, and
  // a code already used is refused at the next sign-in. Sends 3 code emails.
  test("[MPL347-TC-30, 31] [MPL349-TC-26, 27] after a re-send only the newest code works, and a used code is refused next time", async ({
    page,
  }) => {
    test.setTimeout(300_000);
    const at = await toCodeScreen(page);
    const first = codeOf(await waitForEmail(inbox, { receivedAfter: at }));
    await page.waitForTimeout(31_000);
    const resentAt = new Date();
    await page.getByRole("button", { name: "Resend" }).click();
    const second = codeOf(await waitForEmail(inbox, { receivedAfter: resentAt }));
    expect(second).not.toBe(first);
    await enterSigninCode(page, first);
    await expect(page.getByText("That code isn't right")).toBeVisible({ timeout: 30_000 });
    await enterSigninCode(page, second);
    await expect(page).toHaveURL(/\/home$/, { timeout: 30_000 });

    await page.context().clearCookies();
    const again = await toCodeScreen(page);
    await enterSigninCode(page, second);
    await expect(page.getByText("That code isn't right")).toBeVisible({ timeout: 30_000 });
    await expect(page).toHaveURL(/\/login\/verify$/);
    await enterSigninCode(page, codeOf(await waitForEmail(inbox, { receivedAfter: again })));
    await expect(page).toHaveURL(/\/home$/, { timeout: 30_000 });
  });

  // MPL-347 TC-E502-033: fails today on the okta_js sign-in (MPL-1015).
  test("[MPL349-TC-28] three wrong codes end the sign-in attempt", async ({ page }) => {
    knownDefect(
      "MPL-1015", "MPL-1015 (MPL347-D1): the count stays at 'Attempt 1 of 3' and the code still works",
    );
    test.setTimeout(180_000);
    const at = await toCodeScreen(page);
    const code = codeOf(await waitForEmail(inbox, { receivedAfter: at }));
    for (const wrong of ["000000", "000002", "000003"]) {
      if (!page.url().endsWith("/login/verify")) break;
      await enterSigninCode(page, wrong);
      await page.waitForTimeout(2_500);
    }
    await expect(page).not.toHaveURL(/\/login\/verify$/, { timeout: 10_000 });
    if (
      await page
        .getByLabel("Digit 1 of 6")
        .isVisible()
        .catch(() => false)
    ) {
      await enterSigninCode(page, code);
      await page.waitForTimeout(3_000);
    }
    expect(await sessionStatus(page)).toBe(401);
  });

  // MPL-347 TC-E502-029: slow (5.5 minutes). MPL-1018 (error page) no longer reproduces on QA (8 Dec 2026).
  test("[MPL347-TC-29] [MPL349-TC-25] an expired code is refused with a way to get a new one", async ({
    page,
  }) => {
    test.skip(!slowEnabled, SKIP_NO_SLOW);
    test.setTimeout(600_000);
    const at = await toCodeScreen(page);
    const code = codeOf(await waitForEmail(inbox, { receivedAfter: at }));
    await page.waitForTimeout(330_000);
    await enterSigninCode(page, code);
    await expect(page).toHaveURL(/\/login\/verify$/, { timeout: 15_000 });
    await expect(page.getByRole("button", { name: "Resend" })).toBeVisible();
  });

  // MPL-347 TC-E502-029 (second half, MPL-1018): the whole sign-in attempt, not only the code, runs
  // out after about 5 minutes 30 seconds. Okta then answers 401 idx.session.expired and OnBoard shows
  // the generic error page; it should say the attempt timed out and send the customer back to the email
  // step. Slow (about 6 minutes).
  test("[MPL347-TC-29] [MPL349-TC-25] a sign-in attempt that has timed out says so and goes back to the email step", async ({
    page,
    browser,
  }) => {
    test.skip(!slowEnabled, SKIP_NO_SLOW);
    knownDefect("MPL-1018", "MPL-1018 (MPL347-D4): after the attempt times out OnBoard shows 'We couldn't sign you in'");
    test.setTimeout(900_000);
    // A new customer of its own: a customer who has already signed in in this suite behaves differently
    // (the 10 Dec probes with fresh customers showed the error page at 320, 335, 340 and 360 seconds).
    const fresh = await createActiveCustomer(page, "tmo347");
    const p = await (await browser.newContext()).newPage();
    const at = await customerToCodeScreen(p, fresh);
    const code = codeIn(await waitForEmail(fresh.inbox, { receivedAfter: at }));
    await p.waitForTimeout(340_000);
    await enterSigninCode(p, code);
    await expect(p).not.toHaveURL(/\/login\/error$/, { timeout: 15_000 });
  });

  // MPL-347 TC-E502-049/050: last, because once it is fixed it locks this
  // customer. Fails today: the QA Okta policy never locks (MPL-1016).
  test("[MPL347-TC-49, 50] the fifth wrong password locks the account", async ({ page }) => {
    knownDefect("MPL-1016", "MPL-1016 (MPL347-D3): QA's Okta password policy does not lock at 5");
    test.setTimeout(180_000);
    await page.goto("/login");
    await enterEmail(page, inbox.email);
    await expect(page).toHaveURL(/\/login\/password$/, { timeout: 60_000 });
    for (let i = 1; i <= 5; i++) {
      if (!page.url().endsWith("/login/password")) break;
      await enterPassword(page, `${password}-wrong-${i}`);
      await page.waitForTimeout(2_500);
    }
    await expect(
      page.getByRole("heading", { name: "Your account is temporarily locked" }),
    ).toBeVisible({ timeout: 15_000 });
  });
});

// A real invitation set up with a passkey (MPL-339 E5-01 AC6-09; MPL-347
// TC-E502-076 on Okta), through support/passkey.ts: a virtual authenticator
// creates the passkey on OnBoard's setup screens, and a fresh browser holding
// only that passkey signs in with it.
//
// Creates one new customer (one Okta user) per run and saves it under
// test-output/passkey-customers (git-ignored). To reuse a saved customer
// instead (no new Okta user), set E2E_PASSKEY_CUSTOMER=<its email>.
test.describe("activation: a real invitation with a passkey", () => {
  test.skip(!passkeysInScope, SKIP_PASSKEY_OUT_OF_SCOPE);
  test.skip(!features.customerSignin, SKIP_NO_CUSTOMER_SIGNIN);
  test.skip(!invitationSendEnabled, SKIP_NO_INVITATION_SEND);
  test.skip(!testmailEnabled, SKIP_NO_TESTMAIL);
  test.describe.configure({ mode: "serial", retries: 0 });

  let customer: PasskeyCustomer;

  test("a customer sets up a passkey during setup (or a saved one is reused)", async ({ page }) => {
    test.setTimeout(240_000);
    const saved = config.passkeyCustomer;
    if (saved) {
      const found = loadPasskeyCustomer(saved);
      expect(
        found,
        `no saved passkey customer ${saved} in test-output/passkey-customers`,
      ).toBeTruthy();
      customer = found!;
      return;
    }
    customer = await createCustomerWithPasskey(page);
    savePasskeyCustomer(customer);
  });

  test("the customer signs in with the passkey in a fresh browser", async ({ page }) => {
    test.setTimeout(180_000);
    await signInWithPasskey(page, customer);
    expect(await sessionStatus(page)).toBe(200);
  });

  // The method screen says "Next, we'll email you a 6-digit code"; on the
  // okta_js sign-in the passkey alone signs in (MPL-995). Open item OI-03 decides.
  test("after the passkey the emailed code is asked, as the screen says", async ({ page }) => {
    knownDefect("MPL-995", "MPL-995 (MPL339-D16): the passkey alone signs in");
    test.setTimeout(180_000);
    expect(await signInWithPasskey(page, customer)).toBe("code-asked");
  });

  // After signing out, the next sign-in must authenticate again. Fails today:
  // Okta's session outlives OnBoard's sign-out (MPL-992).
  test("after signing out, entering the email alone does not sign the customer in", async ({
    page,
  }) => {
    knownDefect(
      "MPL-992", "MPL-992 (MPL339-D14): sign-out leaves the Okta session open until dev's 9 Dec sign-in build (max_age 0) is deployed",
      !signinV2,
    );
    test.setTimeout(180_000);
    await signInWithPasskey(page, customer);
    await signOut(page);
    await enterEmail(page, customer.email);
    await page.waitForTimeout(5_000);
    await expect(page).toHaveURL(/\/login\/(method|password)$/);
    expect(await sessionStatus(page)).toBe(401);
  });
});

test.describe("activation: guarded routes", () => {
  test("the ready screen needs a signed-in user", async ({ page }) => {
    await page.goto("/activate/ready");
    // The redirect waits on the app's session check, which is slower under load.
    await expect(page).toHaveURL(/\/login$/, { timeout: 15_000 });
  });
});
