import { expect, test } from "@playwright/test";
import { INVITE, RESEND, invitationApi, post } from "../../support/invitation";
import {
  environment,
  invitationApiKey,
  invitationData,
  invitationEnabled,
  invitationSendEnabled,
  newInviteEmail,
  SKIP_NO_INVITATION_SEND,
} from "../../support/test-data";
import { newTestmailInbox, testmailEnabled } from "../../support/testmail";

// invitation-service API (services/invitation-service): invites a person to a
// customer tenant. It records them through the user-service, and Okta sends
// the invitation email. Customers are invited; staff are not (they sign in
// with their McKesson account, see staff-login.spec.ts).
//
// Locally Playwright does not start the service (it needs the user-service,
// PostgreSQL and Okta): start it yourself and set E2E_INVITATION=true. On a
// deployed target (E2E_ENV=testing) the specs run whenever
// E2E_INVITATION_API_KEY is set.
//   E2E_INVITATION_SEND=true   also create real invitations in Okta. They go to a
//                              testmail.app inbox when TESTMAIL_* is set, else to
//                              a never-sent address.
// Tenant codes and addresses: test-data/invitations.json and the profile's
// inviteTenantCode / inviteEmailDomain (test-data/environments.json).

const SKIP_NO_SERVICE = environment.startServers
  ? "set E2E_INVITATION=true with the invitation service running"
  : `set E2E_INVITATION_API_KEY for the invitation service on E2E_ENV=${environment.name}`;

// The deployed ingress allows 2 requests per second; one at a time keeps the
// specs well under it (post() also waits out a rate-limit answer).
test.describe.configure({ mode: "serial" });

test.describe("invitation service: health", () => {
  test.skip(!invitationEnabled, SKIP_NO_SERVICE);
  // A deployed ingress exposes only /invitationService: /livez and /health
  // there reach the web app (which answers 200 with HTML), not the service.
  test.skip(
    !environment.startServers,
    `the health routes are not exposed on E2E_ENV=${environment.name} (only /invitationService is)`,
  );

  test("the service is alive", async () => {
    const api = await invitationApi();
    const res = await api.get("/livez");
    expect(res.status()).toBe(200);
    await api.dispose();
  });

  test("the service is ready (the user-service answers)", async () => {
    const api = await invitationApi();
    const res = await api.get("/health");
    expect(res.status()).toBe(200);
    await api.dispose();
  });
});

test.describe("invitation service: rejected requests (nothing is sent)", () => {
  test.skip(!invitationEnabled, SKIP_NO_SERVICE);

  test("a wrong API key is refused", async () => {
    test.skip(!invitationApiKey, "the service runs without an API key (local environment)");
    const api = await invitationApi("wrong-key");
    const res = await post(api, INVITE, {
      email: newInviteEmail(),
      tenant_code: invitationData.customerTenantCode,
    });
    expect(res.status()).toBe(401);
    await api.dispose();
  });

  test("an invalid email is rejected", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: invitationData.invalidEmail,
      tenant_code: invitationData.customerTenantCode,
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("an invitation without a tenant is rejected", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, { email: newInviteEmail() });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("an invitation with both a tenant uid and a tenant code is rejected", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: newInviteEmail(),
      tenant_code: invitationData.customerTenantCode,
      tenant_uid: "00000000-0000-0000-0000-000000000002",
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("an unknown tenant code is rejected", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: newInviteEmail(),
      tenant_code: invitationData.unknownTenantCode,
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("the internal McKesson tenant cannot be invited to (staff are not invited)", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: newInviteEmail(),
      tenant_code: invitationData.internalTenantCode,
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("resending to an address with no invitation answers 404", async () => {
    const api = await invitationApi();
    const res = await post(api, RESEND, { email: newInviteEmail() });
    expect(res.status()).toBe(404);
    await api.dispose();
  });
});

test.describe("invitation service: sending invitations", () => {
  test.skip(!invitationSendEnabled, SKIP_NO_INVITATION_SEND);
  // One address through invite -> invite again -> resend.

  const email = testmailEnabled
    ? newTestmailInbox(invitationData.inviteEmailPrefix).email
    : newInviteEmail();

  test("inviting a new address records them as invited", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, { email, tenant_code: invitationData.customerTenantCode });
    expect(res.status()).toBe(201);
    const body = await res.json();
    expect(body).toMatchObject({ email, status: "invited" });
    expect(body.tenant_uids).toHaveLength(1);
    await api.dispose();
  });

  test("inviting the same address again re-sends the email and keeps them invited", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, { email, tenant_code: invitationData.customerTenantCode });
    expect([200, 201]).toContain(res.status());
    expect(await res.json()).toMatchObject({ email, status: "invited" });
    await api.dispose();
  });

  test("resending to a pending invitation sends a new email", async () => {
    const api = await invitationApi();
    const res = await post(api, RESEND, { email });
    expect(res.status()).toBe(200);
    expect(await res.json()).toMatchObject({ email, status: "invited" });
    await api.dispose();
  });
});
