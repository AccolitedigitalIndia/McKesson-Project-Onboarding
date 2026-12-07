import { randomBytes } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { expect, type Page } from "@playwright/test";
import { inviteCustomer } from "./invitation";
import { enterCode, enterEmail } from "./signin";
import { invitationData } from "./test-data";
import {
  activationLink,
  activationToken,
  newTestmailInbox,
  waitForEmail,
  type TestmailInbox,
} from "./testmail";
import { addPasskeys, addVirtualAuthenticator, getPasskeys, type VirtualPasskey } from "./webauthn";

// Passkeys for real test customers (deployed target, real Okta).
//
// A passkey is not a secret anyone chooses (there is no "passkey 191213"): it
// is a key pair the device creates at setup. The private key stays on the
// device (here Chromium's virtual authenticator, which also stands in for the
// face / fingerprint / PIN check); Okta keeps only the public key. So the way
// to test passkeys with any email is to let each test customer create their
// own during setup, then load that passkey into a fresh browser to sign in.
//
//   const customer = await createCustomerWithPasskey(page);          // new email
//   const result = await signInWithPasskey(otherPage, customer);     // "signed-in" | "code-asked"
//
// Each call to createCustomerWithPasskey() invites one new customer (one Okta
// user, one or two emails). To reuse a customer across runs instead (the QA
// org allows 10 users), save it with savePasskeyCustomer() and load it with
// loadPasskeyCustomer(email). The file holds the passkey's private key and the
// password: it is written under test-output/ (git-ignored), never commit or
// share it, and delete it with the test user.

export interface PasskeyCustomer {
  email: string;
  inbox: TestmailInbox;
  password: string;
  passkeys: VirtualPasskey[];
}

const STORE = "test-output/passkey-customers";
const codeOf = (mail: { subject?: string; text?: string }) =>
  `${mail.subject ?? ""} ${mail.text ?? ""}`.match(/\b(\d{6})\b/)?.[1];

/**
 * Invites a new customer (testmail.app inbox) and sets the account up on
 * OnBoard's pages with a password and a passkey made by a virtual
 * authenticator in `page`. Needs a deployed target with the invitation
 * service, testmail.app and E2E_INVITATION_SEND=true.
 */
export async function createCustomerWithPasskey(
  page: Page,
  {
    prefix = `${invitationData.activationEmailPrefix}-pk`,
    tenantCode = invitationData.activationTenantCode,
  }: { prefix?: string; tenantCode?: string } = {},
): Promise<PasskeyCustomer> {
  const inbox = newTestmailInbox(prefix);
  // Meets Okta's default policy; random per customer, never logged.
  const password = `Qa-${randomBytes(6).toString("hex")}-Zz9!`;
  const invitedAt = new Date(Date.now() - 5_000);
  await inviteCustomer(inbox.email, tenantCode);
  const token = activationToken(
    activationLink(await waitForEmail(inbox, { receivedAfter: invitedAt })),
  );

  const authenticator = await addVirtualAuthenticator(page);
  await page.goto(`/activate?token=${encodeURIComponent(token)}`);
  await expect(page).toHaveURL(/\/activate\/login$/, { timeout: 30_000 });
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(/\/activate\/password$/, { timeout: 30_000 });
  const passwordSetAt = new Date();
  await page.getByLabel("Create Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Continue" }).click();
  // The passkey prompt opens by itself and the virtual authenticator approves it.
  await expect(page).toHaveURL(/\/activate\/(second-step|ready)$/, { timeout: 60_000 });
  if (page.url().endsWith("/activate/second-step")) {
    const code = codeOf(await waitForEmail(inbox, { receivedAfter: passwordSetAt }));
    for (let i = 0; i < 6; i++) await page.getByLabel(`Digit ${i + 1} of 6`).fill(code![i]!);
    await page.getByRole("button", { name: "Verify and finish" }).click();
  }
  await expect(page).toHaveURL(/\/activate\/ready$/, { timeout: 30_000 });
  const go = page.getByRole("button", { name: "Continue to onboarding" });
  await expect(go).not.toHaveAttribute("aria-disabled", "true");
  await go.click();
  await expect(page).toHaveURL(/\/home$|\/onboarding/, { timeout: 30_000 });

  const passkeys = await getPasskeys(authenticator);
  expect(passkeys.length, "the setup created a passkey").toBeGreaterThan(0);
  return { email: inbox.email, inbox, password, passkeys };
}

/**
 * Signs `customer` in from `page` (use a fresh browser context) with their
 * passkey: email -> "Log in with a passkey". Enters the emailed code if one
 * is asked for. Returns whether a code was asked (open item OI-03 / MPL-995).
 */
export async function signInWithPasskey(
  page: Page,
  customer: PasskeyCustomer,
): Promise<"signed-in" | "code-asked"> {
  const authenticator = await addVirtualAuthenticator(page);
  await addPasskeys(authenticator, customer.passkeys);
  await page.goto("/login");
  await enterEmail(page, customer.email);
  await expect(page).toHaveURL(/\/login\/method$/, { timeout: 60_000 });
  const askedAt = new Date();
  await page.getByRole("button", { name: "Log in with a passkey" }).click();
  await page.waitForURL(/\/home$|\/onboarding|\/login\/verify$/, { timeout: 60_000 });
  if (!page.url().endsWith("/login/verify")) return "signed-in";
  const code = codeOf(await waitForEmail(customer.inbox, { receivedAfter: askedAt }));
  await enterCode(page, code!);
  await expect(page).toHaveURL(/\/home$|\/onboarding/, { timeout: 30_000 });
  return "code-asked";
}

/** Keeps the customer (with the passkey's private key) for a later run. Git-ignored. */
export function savePasskeyCustomer(customer: PasskeyCustomer): string {
  mkdirSync(STORE, { recursive: true });
  const file = `${STORE}/${customer.inbox.tag}.json`;
  writeFileSync(file, JSON.stringify(customer, null, 2));
  return file;
}

/** A customer saved by savePasskeyCustomer(), by email; undefined if none is saved. */
export function loadPasskeyCustomer(email: string): PasskeyCustomer | undefined {
  const tag = email.split("@")[0]!.split(".").slice(1).join(".");
  const file = `${STORE}/${tag}.json`;
  return existsSync(file) ? (JSON.parse(readFileSync(file, "utf8")) as PasskeyCustomer) : undefined;
}
