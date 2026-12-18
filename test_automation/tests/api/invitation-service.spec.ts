import { expect, test } from "@playwright/test";
import {
  INVITE,
  INVITE_ACCEPTED,
  RECOVERY_STATE,
  RESEND,
  expectInvitationBody,
  invitationApi,
  oktaAccountState,
  post,
} from "../../support/invitation";
import {
  environment,
  invitationApiKey,
  invitationData,
  invitationEnabled,
  invitationSendEnabled,
  invitationV2,
  newInviteEmail,
  SKIP_NO_INVITATION_SEND,
  SKIP_NO_INVITATION_V2,
} from "../../support/test-data";
import { aliasEnabled, newInbox, SKIP_NO_ALIAS } from "../../support/mailbox";

// invitation-service API (services/mckesson-onboard-invitation-service): invites a person to a
// customer tenant. It records them through the user-service, and Okta sends
// the invitation email. Customers are invited; staff are not (they sign in
// with their McKesson account, see staff-login.spec.ts).
//
// Locally Playwright does not start the service (it needs the user-service,
// PostgreSQL and Okta): start it yourself and set E2E_INVITATION=true. On a
// deployed target (E2E_ENV=testing) the specs run whenever
// E2E_INVITATION_API_KEY is set.
//   E2E_INVITATION_SEND=true   also create real invitations in Okta. They go to a
//                              test alias (E2E_MAIL_BASE, support/mailbox.ts); without one those
//                              specs are skipped (the QA Okta org accepts only @bounteous.com).
// Tenant codes and addresses: test-data/invitations.json and the profile's
// inviteTenantCode / inviteEmailDomain (test-data/environments.json).

const SKIP_NO_SERVICE = environment.startServers
  ? "set E2E_INVITATION=true with the invitation service running"
  : `set E2E_INVITATION_API_KEY for the invitation service on E2E_ENV=${environment.name}`;

// The deployed ingress allows 2 requests per second; one at a time keeps the
// specs well under it (post() also waits out a rate-limit answer). Each group below runs in
// order; a failure in one group does not skip the others.

test.describe("invitation service: health", () => {
  test.describe.configure({ mode: "serial" });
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
  test.describe.configure({ mode: "serial" });
  test.skip(!invitationEnabled, SKIP_NO_SERVICE);

  test("[MPL348-TC-22] a wrong API key is refused", async () => {
    test.skip(!invitationApiKey, "the service runs without an API key (local environment)");
    const api = await invitationApi("wrong-key");
    const res = await post(api, INVITE, {
      email: newInviteEmail(),
      tenant_code: invitationData.customerTenantCode,
    });
    expect(res.status()).toBe(401);
    await api.dispose();
  });

  test("[MPL348-TC-2] an invalid email is rejected", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: invitationData.invalidEmail,
      tenant_code: invitationData.customerTenantCode,
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("[MPL348-TC-2] an invitation without a tenant is rejected", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, { email: newInviteEmail() });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("[MPL348-TC-2] an invitation with both a tenant uid and a tenant code is rejected", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: newInviteEmail(),
      tenant_code: invitationData.customerTenantCode,
      tenant_uid: "00000000-0000-0000-0000-000000000002",
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("[MPL348-TC-2] an unknown tenant code is rejected", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: newInviteEmail(),
      tenant_code: invitationData.unknownTenantCode,
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  // Staff are not invited: no internal tenant takes a customer invitation. McKesson, Provider
  // Solutions (PS) and SES are the reserved internal tenants (ADR-0008); where a tenant does not
  // exist yet (an older database) the answer is the same 422.
  for (const code of [invitationData.internalTenantCode, "PS", "SES"]) {
    test(`[MPL348-TC-2] the internal tenant ${code} cannot be invited to (staff are not invited)`, async () => {
      const api = await invitationApi();
      const res = await post(api, INVITE, { email: newInviteEmail(), tenant_code: code });
      expect(res.status()).toBe(422);
      await api.dispose();
    });
  }

  test("[MPL348-TC-10] resending to an address with no invitation answers 404", async () => {
    const api = await invitationApi();
    const res = await post(api, RESEND, { email: newInviteEmail() });
    expect(res.status()).toBe(404);
    await api.dispose();
  });

  test("[MPL348-TC-22] a request without an API key is refused", async () => {
    test.skip(!invitationApiKey, "the service runs without an API key (local environment)");
    const api = await invitationApi("");
    const res = await post(api, RESEND, { email: newInviteEmail() });
    expect(res.status()).toBe(401);
    await api.dispose();
  });

  // A customer invitation never carries staff attributes (MPL-344 TC-AC1-23).
  test("an unexpected field such as an AD group is refused", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: newInviteEmail(),
      tenant_code: invitationData.customerTenantCode,
      ad_group: "OnBoard-Staff-Admins",
    });
    expect(res.status()).toBe(422);
    expect(JSON.stringify(await res.json())).toContain("extra_forbidden");
    await api.dispose();
  });

  test("a first name longer than 100 characters is rejected", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: newInviteEmail(),
      tenant_code: invitationData.customerTenantCode,
      first_name: "A".repeat(101),
    });
    expect(res.status()).toBe(422);
    expect(JSON.stringify(await res.json())).toContain("first_name");
    await api.dispose();
  });

  test("an empty first name is rejected", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: newInviteEmail(),
      tenant_code: invitationData.customerTenantCode,
      first_name: "",
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });
});

// Every response carries x-request-id: the caller's own when it is a safe
// value (letters, digits, - and _, up to 64), otherwise a generated one
// (ADR-0005; MPL-344 TC-AC5-11/12). Uses a resend with no invitation (404), so
// nothing reaches Okta.
test.describe("invitation service: correlation ID", () => {
  test.describe.configure({ mode: "serial" });
  test.skip(!invitationEnabled, SKIP_NO_SERVICE);

  const resendWith = async (headers: Record<string, string>) => {
    const api = await invitationApi();
    const res = await api.post(RESEND, { data: { email: newInviteEmail() }, headers });
    await api.dispose();
    return res;
  };

  test("a correlation ID sent by the caller comes back on the response", async () => {
    const id = `QA-CORR-${Date.now()}`;
    const res = await resendWith({ "X-Request-Id": id });
    expect(res.status()).toBe(404);
    expect(res.headers()["x-request-id"]).toBe(id);
  });

  test("without one, each response gets its own generated ID", async () => {
    const first = (await resendWith({})).headers()["x-request-id"];
    const second = (await resendWith({})).headers()["x-request-id"];
    expect(first).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
    expect(second).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
    expect(second).not.toBe(first);
  });

  test("an unsafe value is replaced, not echoed", async () => {
    const res = await resendWith({ "X-Request-Id": "bad id;inject" });
    const id = res.headers()["x-request-id"];
    expect(id).not.toContain("inject");
    expect(id).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
  });
});

// POST /invitationService/recovery-state: Okta's state of an account, read
// only (MPL-344 TC-AC1-17). It asks Okta, but never creates or changes a user.
test.describe("invitation service: Okta account state (read only)", () => {
  test.describe.configure({ mode: "serial" });
  test.skip(!invitationEnabled, SKIP_NO_SERVICE);

  test("reading an account state without the API key is refused", async () => {
    test.skip(!invitationApiKey, "the service runs without an API key (local environment)");
    const api = await invitationApi("");
    const res = await post(api, RECOVERY_STATE, { email: newInviteEmail() });
    expect(res.status()).toBe(401);
    await api.dispose();
  });

  // Asks the service itself (no fallback to Okta): on QA it answers 502 until MPL-1057 is fixed.
  test("an address Okta does not know answers 404", async () => {
    const api = await invitationApi();
    const res = await post(api, RECOVERY_STATE, { email: newInviteEmail() });
    expect(res.status()).toBe(404);
    await api.dispose();
  });

  test("an invalid email is rejected before Okta is asked", async () => {
    const api = await invitationApi();
    const res = await post(api, RECOVERY_STATE, { email: invitationData.invalidEmail });
    expect(res.status()).toBe(422);
    await api.dispose();
  });
});

test.describe("invitation service: sending invitations", () => {
  test.describe.configure({ mode: "serial" });
  test.skip(!invitationSendEnabled, SKIP_NO_INVITATION_SEND);
  test.skip(!aliasEnabled, SKIP_NO_ALIAS);
  // One address through invite -> invite again -> resend. Only the address is needed, not its mail.

  const email = aliasEnabled ? newInbox(invitationData.inviteEmailPrefix).email : newInviteEmail();

  test("[MPL348-TC-1] inviting a new address records them as invited", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, { email, tenant_code: invitationData.customerTenantCode });
    expect(INVITE_ACCEPTED).toContain(res.status());
    const body = await res.json();
    expectInvitationBody(res.status(), body, email);
    if (res.status() === 201) expect(body.tenant_uids).toHaveLength(1);
    await api.dispose();
  });

  // Before MPL-971 the same address was invited again (the email re-sent, 200/201). Now an address
  // that already has the tenant answers 409 `already_member` and no email goes out.
  test("[MPL348-TC-21] inviting the same address for the same tenant again keeps them invited", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, { email, tenant_code: invitationData.customerTenantCode });
    if (invitationV2) expect(res.status()).toBe(409);
    if (res.status() === 409) {
      expect(JSON.stringify(await res.json())).toContain("already_member");
    } else {
      expect([200, 201]).toContain(res.status());
      expect(await res.json()).toMatchObject({ email, status: "invited" });
    }
    await api.dispose();
  });

  test("Okta holds the invited person as PROVISIONED (created, activation email sent)", async () => {
    const state = await oktaAccountState(email);
    expect(state.httpStatus).toBe(200);
    expect(state.status).toBe("PROVISIONED");
    expect(state.passwordChanged ?? null).toBeNull();
  });

  // Last in the group: it needs the service's own read of the user (QA, MPL-1057), so a failure here does not hide the Okta checks above.
  test("[MPL348-TC-9] resending to a pending invitation sends a new email", async () => {
    const api = await invitationApi();
    const res = await post(api, RESEND, { email });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body).toMatchObject({ email, status: "invited" });
    // The activation link and token only ever go to the inbox (TC-AC2-12).
    expect(JSON.stringify(body)).not.toMatch(/token|activation/i);
    await api.dispose();
  });
});

// A customer's primary and secondary contact are separate people on the same
// tenant; re-sends to one never touch the other (MPL-344 TC-AC1-02, AC2-11,
// AC4-20). Sends 4 emails and creates 2 users in Okta per run.
test.describe("invitation service: primary and secondary contacts", () => {
  test.describe.configure({ mode: "serial" });
  test.skip(!invitationSendEnabled, SKIP_NO_INVITATION_SEND);
  test.skip(!aliasEnabled, SKIP_NO_ALIAS);

  const address = (role: string) =>
    aliasEnabled ? newInbox(`${invitationData.inviteEmailPrefix}-${role}`).email : newInviteEmail();
  const primary = address("primary");
  const secondary = address("secondary");
  let tenantUids: string[] = [];

  test("[MPL348-TC-1] the primary contact is invited", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: primary,
      tenant_code: invitationData.customerTenantCode,
      is_primary: true,
    });
    expect(INVITE_ACCEPTED).toContain(res.status());
    tenantUids = (await res.json()).tenant_uids ?? [];
    await api.dispose();
  });

  test("the secondary contact is invited as a separate person on the same tenant", async () => {
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: secondary,
      tenant_code: invitationData.customerTenantCode,
      is_primary: false,
    });
    expect(INVITE_ACCEPTED).toContain(res.status());
    const body = await res.json();
    expectInvitationBody(res.status(), body, secondary);
    if (res.status() === 201) expect(body.tenant_uids).toEqual(tenantUids);
    await api.dispose();
  });

  test("Okta holds both contacts as their own pending users", async () => {
    for (const email of [primary, secondary]) {
      const state = await oktaAccountState(email);
      expect(state.httpStatus, email).toBe(200);
      expect(state.status, email).toBe("PROVISIONED");
    }
  });

  // Last in the group, see above.
  test("two near-simultaneous re-sends both succeed", async () => {
    const api = await invitationApi();
    const [a, b] = await Promise.all([
      post(api, RESEND, { email: secondary }),
      new Promise((r) => setTimeout(r, 300)).then(() => post(api, RESEND, { email: secondary })),
    ]);
    expect(a.status()).toBe(200);
    expect(b.status()).toBe(200);
    await api.dispose();
  });
});

// Dev's MPL-971 / MPL344-D2 / MPL344-D1 change to the invitation service. These specs need the
// service to run that code (E2E_INVITATION_V2=true); none of them creates an Okta user.
const RESET_FACTORS = "/invitationService/reset-factors";

test.describe("invitation service: names Okta would refuse (MPL344-D2)", () => {
  test.describe.configure({ mode: "serial" });
  test.skip(!invitationV2, SKIP_NO_INVITATION_V2);

  for (const [label, value] of [
    ["longer than 50 characters", "A".repeat(51)],
    ["with a digit", "Ann3"],
    ["with markup", "<b>Ann</b>"],
    ["with a new line", "Ann\nLee"],
    ["with no letter", "-- --"],
  ] as const) {
    test(`a first name ${label} is refused before anything is sent to Okta`, async () => {
      const api = await invitationApi();
      const res = await post(api, INVITE, {
        email: newInviteEmail(),
        tenant_code: invitationData.customerTenantCode,
        first_name: value,
      });
      expect(res.status()).toBe(422);
      expect(JSON.stringify(await res.json())).toContain("first_name");
      await api.dispose();
    });
  }

  for (const name of ["O'Brien", "Mary-Jane", "Zoë Müller", "St. John, Jr."]) {
    test(`the name "${name}" passes the name check`, async () => {
      // A valid name with an invalid tenant: 422 about the tenant, not about the name.
      const api = await invitationApi();
      const res = await post(api, INVITE, {
        email: newInviteEmail(),
        tenant_code: "ZZ_NO_SUCH_TENANT",
        first_name: name,
        last_name: name,
      });
      expect(JSON.stringify(await res.json())).not.toContain("first_name");
      await api.dispose();
    });
  }
});

test.describe("invitation service: recovery-state and reset-factors take an Okta user id", () => {
  test.describe.configure({ mode: "serial" });
  test.skip(!invitationV2, SKIP_NO_INVITATION_V2);

  test("recovery-state with both an email and an Okta user id is refused", async () => {
    const api = await invitationApi();
    const res = await post(api, RECOVERY_STATE, {
      email: invitationData.invalidEmail,
      okta_user_id: "00uAAAAAAAAAAAAAAAAA",
    });
    expect(res.status()).toBe(422);
    await api.dispose();
  });

  test("recovery-state with neither is refused", async () => {
    const api = await invitationApi();
    expect((await post(api, RECOVERY_STATE, {})).status()).toBe(422);
    await api.dispose();
  });

  test("an Okta user id with a path in it is refused", async () => {
    const api = await invitationApi();
    expect((await post(api, RECOVERY_STATE, { okta_user_id: "../users" })).status()).toBe(422);
    expect((await post(api, RESET_FACTORS, { okta_user_id: "00u/../x" })).status()).toBe(422);
    await api.dispose();
  });

  test("an Okta user id Okta does not know answers 404", async () => {
    const api = await invitationApi();
    expect(
      (await post(api, RECOVERY_STATE, { okta_user_id: "00uZZZZZZZZZZZZZZZZZ" })).status(),
    ).toBe(404);
    expect(
      (await post(api, RESET_FACTORS, { okta_user_id: "00uZZZZZZZZZZZZZZZZZ" })).status(),
    ).toBe(404);
    await api.dispose();
  });

  test("reset-factors without the API key is refused, and with an unexpected field is refused", async () => {
    const anon = await invitationApi("");
    const refused = await post(anon, RESET_FACTORS, { okta_user_id: "00uZZZZZZZZZZZZZZZZZ" });
    expect([401, 403]).toContain(refused.status());
    await anon.dispose();
    const api = await invitationApi();
    const extra = await post(api, RESET_FACTORS, {
      okta_user_id: "00uZZZZZZZZZZZZZZZZZ",
      email: "a@b.co",
    });
    expect(extra.status()).toBe(422);
    await api.dispose();
  });
});
