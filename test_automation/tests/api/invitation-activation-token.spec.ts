import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";
import { expect, request, test } from "@playwright/test";
import {
  activationLink,
  activationToken,
  assertAddressUnused,
  newInbox,
  SKIP_NO_MAILBOX,
  mailboxEnabled,
  waitForEmail,
} from "../../support/mailbox";
import { INVITE_ACCEPTED, expectInvitationBody } from "../../support/invitation";
import {
  environment,
  invitationApiKey,
  invitationData,
  invitationEnabled,
  urls,
} from "../../support/test-data";

// Invite a new customer and get their activation token from the Okta email.
//
//   1. POST /invitationService (X-API-Key) for a new test alias (support/mailbox.ts) on the
//      activation tenant (PATEL_OPHTHALMOLOGY by default).
//   2. Okta sends the activation email; read it from the test mailbox (Outlook, through Microsoft Graph).
//   3. Take the token from the "Activate Account" link; the customer app's
//      activation page is then  <web>/activate?token=<token>.
//
// Creates a real user in Okta and the database on every run, so it is opt-in:
//   E2E_MAIL_BASE, MS_GRAPH_CLIENT_ID     the mailbox (support/mailbox.ts; npm run mail:login once)
//   E2E_INVITATION_API_KEY                 the invitation service's X-API-Key
// Locally the invitation service is not started by Playwright: also set
// E2E_INVITATION=true with it running.
//
// The token and activation link are written to test-output/activation-token.json
// (latest run) and appended to test-output/activation-tokens.jsonl (every run),
// both git-ignored, and attached to the report.
// They activate a throwaway test account; never paste them into Jira.

const INVITE = "/invitationService";
// Git-ignored. activation-token.json: the latest run; activation-tokens.jsonl: every run.
const OUTPUT_DIR = "test-output";

test.describe("invitation: activation token from the Okta email", () => {
  test.skip(!mailboxEnabled, SKIP_NO_MAILBOX);
  test.skip(
    environment.startServers && !invitationEnabled,
    "the invitation service is not started locally: set E2E_INVITATION=true with it running",
  );
  test.skip(
    !environment.startServers && !invitationApiKey,
    `the invitation service on E2E_ENV=${environment.name} needs E2E_INVITATION_API_KEY`,
  );
  // A retry would invite (and create) a second user: fail once, look, rerun.
  test.describe.configure({ retries: 0 });
  // Okta can take a minute or two to send the email.
  test.setTimeout(180_000);

  test("an invited customer receives an activation token", async () => {
    const inbox = newInbox(invitationData.activationEmailPrefix);
    const { email } = inbox;
    const sentAt = new Date(Date.now() - 5_000); // small allowance for clock skew

    const api = await request.newContext({
      baseURL: urls.invitation,
      ignoreHTTPSErrors: environment.ignoreHttpsErrors,
      extraHTTPHeaders: invitationApiKey ? { "X-API-Key": invitationApiKey } : {},
    });
    await test.step("check the address is not in use", () => assertAddressUnused(email));
    const res = await test.step("invite the address", () =>
      api.post(INVITE, {
        data: { email, tenant_code: invitationData.activationTenantCode, is_primary: true },
      }));
    expect(INVITE_ACCEPTED, await res.text()).toContain(res.status());
    const invited = await res.json();
    expectInvitationBody(res.status(), invited, email);
    await api.dispose();

    const message = await test.step("wait for the Okta activation email", () =>
      waitForEmail(inbox, { receivedAfter: sentAt }));
    const link = activationLink(message);
    const token = activationToken(link);
    expect(token.length).toBeGreaterThan(10);

    const activationUrl = `${urls.web}/activate?token=${encodeURIComponent(token)}`;
    const result = {
      environment: environment.name,
      email,
      uid: invited.uid ?? null, // the 202 answer carries no uid
      tenantCode: invitationData.activationTenantCode,
      token,
      activationUrl,
      emailLink: link,
      createdAt: invited.created_at ?? new Date().toISOString(),
    };
    // Not test-results/: Playwright empties that folder at the start of every run.
    mkdirSync(OUTPUT_DIR, { recursive: true });
    writeFileSync(`${OUTPUT_DIR}/activation-token.json`, JSON.stringify(result, null, 2));
    appendFileSync(
      `${OUTPUT_DIR}/activation-tokens.jsonl`,
      `${JSON.stringify(result)}
`,
    );
    await test.info().attach("activation-token.json", {
      body: JSON.stringify(result, null, 2),
      contentType: "application/json",
    });
  });
});
