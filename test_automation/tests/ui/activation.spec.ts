import { randomBytes } from "node:crypto";
import { type Page } from "@playwright/test";
import { expect, test } from "../../support/fixtures";
import { inviteCustomer, resendInvitation } from "../../support/invitation";
import { enterEmail, enterPassword } from "../../support/signin";
import {
  authData,
  features,
  invitationData,
  invitationSendEnabled,
  SKIP_NO_CUSTOMER_SIGNIN,
  SKIP_NO_INVITATION_SEND,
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

// Invitation / activation flow (/activate?token=...).
//
// 1. Screens that need no account run everywhere.
// 2. "a real invitation" runs on a deployed target with real Okta
//    (E2E_ENV=testing): it invites a new testmail.app address through the
//    invitation service, reads Okta's activation email, and activates the
//    account through OnBoard's pages. Every run creates one user in Okta and
//    the database and uses two activation emails. Needs E2E_INVITATION_SEND=true,
//    E2E_INVITATION_API_KEY and TESTMAIL_API_KEY / TESTMAIL_NAMESPACE.
//    The password is random per run and is never written anywhere.
// 3. The emailed-code and passkey screens still wait for an automated path:
//    the mock accounts they used were removed (MPL-351), and QA's activation
//    asks for no emailed code.

const CONTINUE_AFTER_METHOD = /^Continue( with password)?$/;
const WRONG_CODE = authData.signin.wrongCode;
const SKIP_CODE_STEP =
  "needs an activation that asks for an emailed code: the mock invitations were removed (MPL-351) and QA's activation asks for none";
const SKIP_PASSKEY =
  "passkey activation is not automated against real Okta yet (virtual authenticator on QA's domain; self-signed certificate)";

async function enterCode(page: Page, code: string) {
  for (let i = 0; i < code.length; i++) {
    await page.getByLabel(`Digit ${i + 1} of 6`).fill(code[i]!);
  }
}

// Log In step -> method choice -> password.
async function choosePassword(page: Page) {
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(/\/activate\/method$/);
  await page.getByRole("radio", { name: /Password/ }).check();
  await page.getByRole("button", { name: CONTINUE_AFTER_METHOD }).click();
  await expect(page).toHaveURL(/\/activate\/password$/);
}

async function openInvitation(page: Page, token: string) {
  await page.goto(`/activate?token=${encodeURIComponent(token)}`);
  await expect(page).toHaveURL(/\/activate\/login$/, { timeout: 30_000 });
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
    await openInvitation(page, token);
    await choosePassword(page);
    await page.getByLabel("Create Password", { exact: true }).fill(password);
    await page.getByLabel("Confirm Password", { exact: true }).fill(`${password}x`);
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.getByText("The passwords don't match.")).toBeVisible();
    await expect(page).toHaveURL(/\/activate\/password$/);
  });

  test("activating with a password signs the customer in", async ({ page }) => {
    test.setTimeout(180_000);
    await openInvitation(page, token);
    await choosePassword(page);
    const passwordSetAt = new Date();
    await page.getByLabel("Create Password", { exact: true }).fill(password);
    await page.getByLabel("Confirm Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Continue" }).click();
    // QA goes straight in; an org that asks for the emailed code shows it first.
    await expect(page).toHaveURL(/\/home$|\/activate\/(second-step|ready)$/, { timeout: 60_000 });
    if (page.url().endsWith("/activate/second-step")) {
      const mail = await waitForEmail(inbox, { receivedAfter: passwordSetAt });
      await enterCode(page, `${mail.subject} ${mail.text ?? ""}`.match(/\b(\d{6})\b/)![1]!);
      await page.getByRole("button", { name: "Verify and finish" }).click();
    }
    if (/\/activate\/ready$/.test(page.url())) {
      await page.getByRole("button", { name: "Continue to onboarding" }).click();
    }
    await expect(page).toHaveURL(/\/home$/, { timeout: 30_000 });
  });

  test("the invitation link stops working once the account is active", async ({ page }) => {
    await page.goto(`/activate?token=${encodeURIComponent(token)}`);
    await expect(page).toHaveURL(/\/activate\/expired$/, { timeout: 30_000 });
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
    await page.waitForURL(/\/home$|\/login\/verify$/, { timeout: 30_000 }).catch(() => {});
    // MPL339-D7 (6 Dec): users activated through OnBoard had this password refused.
    expect(page.url(), "the password set during activation was refused (MPL339-D7)").toMatch(
      /\/home$|\/login\/verify$/,
    );
    if (page.url().endsWith("/login/verify")) {
      const mail = await waitForEmail(inbox, { receivedAfter: signedInAt });
      for (const [i, digit] of [
        ...`${mail.subject} ${mail.text ?? ""}`.match(/\b(\d{6})\b/)![1]!,
      ].entries()) {
        await page.getByLabel(`Digit ${i + 1} of 6`).fill(digit);
      }
      await page.getByRole("button", { name: "Verify" }).click();
    }
    await expect(page).toHaveURL(/\/home$/, { timeout: 30_000 });
  });
});

test.describe("activation: emailed code and passkey (not automated yet)", () => {
  test("wrong emailed code shows an error and stays on the code step", async ({ page }) => {
    test.skip(true, SKIP_CODE_STEP);
    await enterCode(page, WRONG_CODE);
    await page.getByRole("button", { name: "Verify and finish" }).click();
    await expect(page.getByText("That code isn't right")).toBeVisible();
    await expect(page.getByText("Attempt 1 of 3.")).toBeVisible();
  });

  test("creating a passkey moves on to the emailed code", async ({ page }) => {
    test.skip(true, SKIP_PASSKEY);
    await addVirtualAuthenticator(page);
    await expect(page).toHaveURL(/\/activate\/second-step$/, { timeout: 15_000 });
  });

  test("a cancelled passkey prompt offers to try again or choose another method", async ({
    page,
  }) => {
    test.skip(true, SKIP_PASSKEY);
    await addVirtualAuthenticator(page, { userVerifies: false });
    await expect(page.getByText("The passkey request was cancelled or timed out.")).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
    await page.getByRole("button", { name: "Choose a different method" }).click();
    await expect(page).toHaveURL(/\/activate\/method$/);
  });
});

test.describe("activation: guarded routes", () => {
  test("the ready screen needs a signed-in user", async ({ page }) => {
    await page.goto("/activate/ready");
    // The redirect waits on the app's session check, which is slower under load.
    await expect(page).toHaveURL(/\/login$/, { timeout: 15_000 });
  });
});
