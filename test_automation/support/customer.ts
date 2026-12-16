import { ActivationPage } from "./pages/activation-page";
import { randomBytes } from "node:crypto";
import type { Page } from "@playwright/test";
import { inviteCustomer } from "./invitation";
import { invitationData } from "./test-data";
import {
  codeIn,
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
  await new ActivationPage(page).setUp(token, password, async (passwordSetAt) =>
    codeIn(await waitForEmail(inbox, { receivedAfter: passwordSetAt })),
  );
  return { inbox, email: inbox.email, password };
}

// Signing in as a real customer is in support/auth/customer.ts; re-exported so older imports work.
export { signInReal, toCodeScreen } from "./auth/customer";
export { codeIn };
export type { TestmailEmail };
