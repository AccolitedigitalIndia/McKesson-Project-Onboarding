import { expect, request, test, type APIRequestContext } from "@playwright/test";
import {
  invitationApiKey,
  invitationData,
  invitationEnabled,
  invitationSendEnabled,
  newInviteEmail,
  urls,
} from "../../support/test-data";

// invitation-service API (services/invitation-service): invites a person to a
// customer tenant. It records them through the user-service, and Okta sends
// the invitation email. Customers are invited; staff are not (they sign in
// with their McKesson account, see staff-login.spec.ts).
//
// Opt-in: the service needs the user-service, PostgreSQL and Okta (secrets from
// Azure Key Vault), so Playwright does not start it. Start it yourself, then:
//   E2E_INVITATION=true            run the read-only and rejection specs
//   E2E_INVITATION_API_KEY=<key>   if the service requires X-API-Key
//   E2E_INVITATION_SEND=true       also create real invitations in Okta
//                                  (sent to .invalid addresses)
// Tenant codes and addresses come from test-data/invitations.json.

const INVITE = "/invitationService";
const RESEND = "/invitationService/resend";

async function invitationApi(apiKey = invitationApiKey): Promise<APIRequestContext> {
  return request.newContext({
    baseURL: urls.invitation,
    extraHTTPHeaders: apiKey ? { "X-API-Key": apiKey } : {},
  });
}

test.describe("invitation service: health", () => {
  test.skip(!invitationEnabled, "set E2E_INVITATION=true with the invitation service running");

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
  test.skip(!invitationEnabled, "set E2E_INVITATION=true with the invitation service running");

  test("a wrong API key is refused", async () => {
    test.skip(!invitationApiKey, "the service runs without an API key (local environment)");
    const api = await invitationApi("wrong-key");
    const res = await api.post(INVITE, {
      data: { email: newInviteEmail(), tenant_code: invitationData.customerTenantCode },
    });
    expect(res.status()).toBe(401);
    await api.dispose();
  });

  test("an invalid email is rejected", async () => {
    const api = await invitationApi();
    const res = await api.post(INVITE, {
      data: { email: invitationData.invalidEmail, tenant_code: invitationData.customerTenantCode },
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("an invitation without a tenant is rejected", async () => {
    const api = await invitationApi();
    const res = await api.post(INVITE, { data: { email: newInviteEmail() } });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("an invitation with both a tenant uid and a tenant code is rejected", async () => {
    const api = await invitationApi();
    const res = await api.post(INVITE, {
      data: {
        email: newInviteEmail(),
        tenant_code: invitationData.customerTenantCode,
        tenant_uid: "00000000-0000-0000-0000-000000000002",
      },
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("an unknown tenant code is rejected", async () => {
    const api = await invitationApi();
    const res = await api.post(INVITE, {
      data: { email: newInviteEmail(), tenant_code: invitationData.unknownTenantCode },
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("the internal McKesson tenant cannot be invited to (staff are not invited)", async () => {
    const api = await invitationApi();
    const res = await api.post(INVITE, {
      data: { email: newInviteEmail(), tenant_code: invitationData.internalTenantCode },
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("resending to an address with no invitation answers 404", async () => {
    const api = await invitationApi();
    const res = await api.post(RESEND, { data: { email: newInviteEmail() } });
    expect(res.status()).toBe(404);
    await api.dispose();
  });
});

test.describe("invitation service: sending invitations", () => {
  test.skip(
    !invitationSendEnabled,
    "creates real invitations in Okta: set E2E_INVITATION=true and E2E_INVITATION_SEND=true",
  );
  // One address through invite -> invite again -> resend.
  test.describe.configure({ mode: "serial" });

  const email = newInviteEmail();

  test("inviting a new address records them as invited", async () => {
    const api = await invitationApi();
    const res = await api.post(INVITE, {
      data: { email, tenant_code: invitationData.customerTenantCode },
    });
    expect(res.status()).toBe(201);
    const body = await res.json();
    expect(body).toMatchObject({ email, status: "invited" });
    expect(body.tenant_uids).toHaveLength(1);
    await api.dispose();
  });

  test("inviting the same address again re-sends the email and keeps them invited", async () => {
    const api = await invitationApi();
    const res = await api.post(INVITE, {
      data: { email, tenant_code: invitationData.customerTenantCode },
    });
    expect([200, 201]).toContain(res.status());
    expect(await res.json()).toMatchObject({ email, status: "invited" });
    await api.dispose();
  });

  test("resending to a pending invitation sends a new email", async () => {
    const api = await invitationApi();
    const res = await api.post(RESEND, { data: { email } });
    expect(res.status()).toBe(200);
    expect(await res.json()).toMatchObject({ email, status: "invited" });
    await api.dispose();
  });
});
