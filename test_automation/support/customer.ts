import { randomBytes } from "node:crypto";
import { expect, type Page } from "@playwright/test";
import { inviteCustomer } from "./invitation";
import { enterCode as enterSigninCode, enterEmail, enterPassword } from "./signin";
import { invitationData } from "./test-data";
import {
  activationLink,
  activationToken,
  newTestmailInbox,
  waitForEmail,
  type TestmailEmail,
  type TestmailInbox,
} from "./testmail";
import { addVirtualAuthenticator } from "./webauthn";

// A real, active customer on a deployed target (real Okta), for specs that need an account to
// sign in with or to reset the password of. It uses one Okta user slot (see okta-slots.ts) and
// two test emails: the invitation, and (where the org asks for it) the setup code.

export interface RealCustomer {
  inbox: TestmailInbox;
  email: string;
  /** The password the customer set at activation. Random per run, never written anywhere. */
  password: string;
}

/** A password that meets Okta's default policy (upper, lower, digit, symbol, 8+). */
export function newPassword(): string {
  return `Qa-${randomBytes(6).toString("hex")}-Zz9!`;
}

/** The 6-digit code in an Okta email (subject or body). */
export function codeIn(mail: { subject?: string; text?: string }): string {
  return `${mail.subject ?? ""} ${mail.text ?? ""}`.match(/\b(\d{6})\b/)![1]!;
}

/** Invites a new testmail address and activates it through OnBoard's pages (no passkey). */
export async function createActiveCustomer(page: Page, prefix = "reset"): Promise<RealCustomer> {
  const inbox = newTestmailInbox(prefix);
  const password = newPassword();
  const invitedAt = new Date(Date.now() - 5_000);
  await inviteCustomer(inbox.email, invitationData.activationTenantCode);
  const token = activationToken(
    activationLink(await waitForEmail(inbox, { receivedAfter: invitedAt })),
  );

  // A refusing virtual authenticator: no real browser or Windows passkey dialog opens.
  await addVirtualAuthenticator(page, { userVerifies: false });
  await page.goto(`/activate?token=${encodeURIComponent(token)}`);
  await expect(page).toHaveURL(/\/activate\/login$/, { timeout: 30_000 });
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(/\/activate\/password$/, { timeout: 30_000 });
  const passwordSetAt = new Date();
  await page.getByLabel("Create Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Continue" }).click();

  await expect(page).toHaveURL(/\/activate\/(passkey|second-step|ready)$/, { timeout: 60_000 });
  if (page.url().endsWith("/activate/passkey")) {
    const skip = page.getByRole("button", { name: "Continue without a passkey" });
    const cancel = page.getByRole("button", { name: "Cancel" });
    await expect(cancel.or(skip)).toBeVisible({ timeout: 30_000 });
    if (!(await skip.isVisible()) && (await cancel.isVisible())) {
      await cancel.click({ timeout: 5_000 }).catch(() => {});
    }
    await expect(skip).toBeVisible({ timeout: 30_000 });
    await skip.click();
  }
  await expect(page).toHaveURL(/\/activate\/(second-step|ready)$/, { timeout: 60_000 });
  if (page.url().endsWith("/activate/second-step")) {
    const mail = await waitForEmail(inbox, { receivedAfter: passwordSetAt });
    const code = codeIn(mail);
    for (let i = 0; i < code.length; i++) {
      await page.getByLabel(`Digit ${i + 1} of 6`).fill(code[i]!);
    }
    await page.getByRole("button", { name: "Verify and finish" }).click();
  }
  await expect(page).toHaveURL(/\/activate\/ready$/, { timeout: 30_000 });
  return { inbox, email: inbox.email, password };
}

/** Email and password to the emailed-code screen. Returns the time the code was asked for. */
export async function toCodeScreen(page: Page, c: RealCustomer, password = c.password) {
  await page.goto("/login");
  await enterEmail(page, c.email);
  await expect(page).toHaveURL(/\/login\/password$/, { timeout: 60_000 });
  const at = new Date();
  await enterPassword(page, password);
  await expect(page).toHaveURL(/\/login\/verify$/, { timeout: 30_000 });
  return at;
}

/** A full sign-in: email, password, the emailed code. Lands on /home. */
export async function signInReal(page: Page, c: RealCustomer, password = c.password) {
  const at = await toCodeScreen(page, c, password);
  await enterSigninCode(page, codeIn(await waitForEmail(c.inbox, { receivedAfter: at })));
  await expect(page).toHaveURL(/\/home$/, { timeout: 30_000 });
}

export type { TestmailEmail };
