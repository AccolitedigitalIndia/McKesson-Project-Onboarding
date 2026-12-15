import { expect, request, test, type APIRequestContext } from "@playwright/test";
import { INVITE, INVITE_ACCEPTED, RESEND, invitationApi, post } from "../../support/invitation";
import { withFreedSlot } from "../../support/okta-slots";
import { environment, invitationApiKey, invitationData, invitationEnabled } from "../../support/test-data";
import {
  SKIP_NO_TESTMAIL,
  newTestmailInbox,
  testmailEnabled,
  waitForEmail,
  type TestmailEmail,
} from "../../support/testmail";

// MPL-344 (E10-01, Okta Management API client): what the invitation service really leaves in Okta.
// It invites real test customers on a deployed target and reads them back from Okta with an admin
// API token (profile, status, groups) and from the testmail inbox (the activation email). Nothing
// here needs the service's own read calls (recovery-state), so it also runs while those fail.
//
// Needs OKTA_ADMIN_API_TOKEN, E2E_INVITATION_SEND=true, a testmail inbox and a deployed target.
// Uses 5 Okta user slots (removed by the clean-up like every other test user).

const ORG = (process.env.OKTA_ORG_URL ?? "https://integrator-9693938.okta.com").replace(/\/+$/, "");
const TOKEN = process.env.OKTA_ADMIN_API_TOKEN ?? "";
const CUSTOMER_GROUP = process.env.E2E_OKTA_CUSTOMER_GROUP ?? "customer";
const SKIP =
  "needs a deployed target, the invitation API key, E2E_INVITATION_SEND=true, OKTA_ADMIN_API_TOKEN and a testmail inbox";

interface OktaUser {
  id: string;
  status: string;
  profile: Record<string, string>;
}

async function okta(): Promise<APIRequestContext> {
  return request.newContext({
    baseURL: ORG,
    extraHTTPHeaders: { Authorization: `SSWS ${TOKEN}`, Accept: "application/json" },
  });
}

/** The Okta user with this login, or null (polls: the service answers before Okta is done). */
async function oktaUser(api: APIRequestContext, login: string, wait = 15_000): Promise<OktaUser | null> {
  const deadline = Date.now() + wait;
  for (;;) {
    const res = await api.get(`/api/v1/users/${encodeURIComponent(login)}`);
    if (res.status() === 200) return (await res.json()) as OktaUser;
    if (res.status() !== 404) throw new Error(`Okta answered ${res.status()} for a user read`);
    if (Date.now() > deadline) return null;
    await new Promise((r) => setTimeout(r, 1500));
  }
}

async function invite(body: Record<string, unknown>) {
  return withFreedSlot(async () => {
    const api = await invitationApi();
    try {
      const res = await post(api, INVITE, { tenant_code: invitationData.customerTenantCode, ...body });
      return { status: res.status(), body: await res.json().catch(() => ({})) };
    } finally {
      await api.dispose();
    }
  });
}

test.describe("Okta Management API client: users created in Okta", () => {
  test.describe.configure({ mode: "serial" });
  test.skip(
    environment.startServers || !TOKEN || !invitationEnabled || !invitationApiKey,
    SKIP,
  );
  test.skip(!testmailEnabled, SKIP_NO_TESTMAIL);

  const primary = newTestmailInbox("m344-primary");
  const secondary = newTestmailInbox("m344-secondary");
  const plain = newTestmailInbox("m344-plain");
  let primaryMail: TestmailEmail | undefined;

  test("[MPL344-TC-AC1-01, AC1-04] a primary contact with a name is created in Okta as PROVISIONED with the given profile", async () => {
    const sentAt = new Date(Date.now() - 2_000);
    const res = await invite({
      email: primary.email,
      is_primary: true,
      first_name: "José",
      last_name: "O'Brien",
    });
    expect(INVITE_ACCEPTED).toContain(res.status);

    const api = await okta();
    const user = await oktaUser(api, primary.email);
    expect(user, "the invited person exists in Okta").not.toBeNull();
    expect(user!.status).toBe("PROVISIONED"); // created STAGED, then activated with the email sent
    expect(user!.profile.login).toBe(primary.email);
    expect(user!.profile.email).toBe(primary.email);
    expect(user!.profile.firstName).toBe("José");
    expect(user!.profile.lastName).toBe("O'Brien");
    await api.dispose();
    primaryMail = await waitForEmail(primary, { receivedAfter: sentAt });
  });

  test("[MPL344-TC-AC1-04, AC1-08] with no name given Okta gets the defaults Test / User (MPL344-D3)", async () => {
    const res = await invite({ email: plain.email });
    expect(INVITE_ACCEPTED).toContain(res.status);
    const api = await okta();
    const user = await oktaUser(api, plain.email);
    expect(user).not.toBeNull();
    expect(user!.profile.firstName).toBe("Test");
    expect(user!.profile.lastName).toBe("User");
    await api.dispose();
  });

  test("[MPL344-TC-AC1-02] a secondary contact is a separate Okta user with its own login", async () => {
    const res = await invite({ email: secondary.email, is_primary: false });
    expect(INVITE_ACCEPTED).toContain(res.status);
    const api = await okta();
    const a = await oktaUser(api, primary.email);
    const b = await oktaUser(api, secondary.email);
    expect(b).not.toBeNull();
    expect(b!.id).not.toBe(a!.id);
    expect(b!.status).toBe("PROVISIONED");
    await api.dispose();
  });

  test("[MPL344-TC-AC1-03] the customer is in the customer group and no other (placed by an Okta group rule, not by the client)", async () => {
    const api = await okta();
    const user = await oktaUser(api, primary.email);
    const res = await api.get(`/api/v1/users/${user!.id}/groups`);
    expect(res.status()).toBe(200);
    const groups = ((await res.json()) as { profile: { name: string } }[]).map((g) => g.profile.name);
    // The client assigns no group: an Okta group rule (every address outside @bounteous.com) does.
    expect(groups.filter((g) => g !== "Everyone")).toEqual([CUSTOMER_GROUP]);
    await api.dispose();
  });

  test("[MPL344-TC-AC2-09] the activation email goes only to the invited address, from Okta's org, with a link to it", async () => {
    expect(primaryMail, "the email of the first test").toBeTruthy();
    const mail = primaryMail!;
    const links = [...(mail.html ?? mail.text ?? "").matchAll(/https?:\/\/[^\s<>"')]+/g)].map((m) => m[0]);
    expect(links.some((l) => new URL(l).host === new URL(ORG).host)).toBe(true);
    // It carries the person's name, not the address (MPL344-D3 fixed on dev).
    expect(`${mail.html ?? ""}${mail.text ?? ""}`).toContain("José");
  });

  test("[MPL344-TC-AC1-11] a first and last name of exactly 50 characters (Okta's maximum) are created as given", async () => {
    const inbox = newTestmailInbox("m344-max");
    const name = "A".repeat(50);
    const res = await invite({ email: inbox.email, first_name: name, last_name: name });
    expect(INVITE_ACCEPTED).toContain(res.status);
    const api = await okta();
    const user = await oktaUser(api, inbox.email);
    expect(user!.profile.firstName).toBe(name);
    expect(user!.profile.lastName).toBe(name);
    await api.dispose();
  });

  test("[MPL344-TC-AC1-10] accents, hyphens, apostrophes and punctuation in a name reach Okta as given", async () => {
    const inbox = newTestmailInbox("m344-intl");
    const res = await invite({ email: inbox.email, first_name: "Zoë-Marie", last_name: "St. John, Jr." });
    expect(INVITE_ACCEPTED).toContain(res.status);
    const api = await okta();
    const user = await oktaUser(api, inbox.email);
    expect(user!.profile.firstName).toBe("Zoë-Marie");
    expect(user!.profile.lastName).toBe("St. John, Jr.");
    await api.dispose();
  });

  test("[MPL344-TC-AC1-12] a name one character over Okta's maximum (51) is answered 422 and no Okta user is created", async () => {
    const inbox = newTestmailInbox("m344-over");
    const res = await invite({ email: inbox.email, first_name: "A".repeat(51) });
    expect(res.status).toBe(422);
    const api = await okta();
    expect(await oktaUser(api, inbox.email, 0)).toBeNull();
    await api.dispose();
  });

  test("[MPL344-TC-AC1-12, AC1-18] a name Okta would refuse is answered 422 and no Okta user is created (MPL344-D2)", async () => {
    const inbox = newTestmailInbox("m344-bad");
    const res = await invite({ email: inbox.email, first_name: "<script>alert(1)</script>" });
    expect(res.status).toBe(422);
    const api = await okta();
    expect(await oktaUser(api, inbox.email, 0)).toBeNull();
    await api.dispose();
  });

  test("[MPL344-TC-AC2-06] a re-send to a pending customer sends a new email (needs the service's Okta read, MPL339-D18)", async () => {
    const api = await invitationApi();
    const sentAt = new Date(Date.now() - 2_000);
    const res = await post(api, RESEND, { email: secondary.email });
    expect(res.status()).toBe(200);
    await waitForEmail(secondary, { receivedAfter: sentAt });
    await api.dispose();
  });
});
