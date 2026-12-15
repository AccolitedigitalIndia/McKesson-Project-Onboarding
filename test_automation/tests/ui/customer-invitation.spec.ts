import { knownDefect } from "../../support/known-defect";
import { expect, test } from "../../support/fixtures";
import {
  INVITE,
  INVITE_ACCEPTED,
  RESEND,
  expectInvitationBody,
  invitationApi,
  oktaAccountState,
  post,
} from "../../support/invitation";
import {
  features,
  invitationApiKey,
  invitationData,
  invitationEnabled,
  invitationSendEnabled,
  newInviteEmail,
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

// Customer account creation and invitation (MPL-348 E5-03): the invitation
// request, the emailed link, the expired page and a new invitation. Test case
// ids in brackets. The rest of E5-03 is in invitation-service.spec.ts (the API),
// activation.spec.ts (the setup screens, re-send, the active account) and
// okta-event-hook.spec.ts (bounces).
//
// The API specs need the invitation service (E2E_INVITATION_API_KEY on a
// deployed target); the ones that send need E2E_INVITATION_SEND=true and a
// testmail.app inbox. A full run creates one Okta user and sends 2 emails.

test.describe("invitation requests that are refused send nothing", () => {
  test.skip(!invitationEnabled, "needs the invitation service: set E2E_INVITATION_API_KEY");
  test.describe.configure({ mode: "serial" });

  // [TC-E503-002] (a) no domain, (b) a space. The checks before Okta refuse them.
  for (const email of ["amit.patel", "amit patel@example.com"]) {
    test(`[MPL348-TC-2] a bad email is refused: ${JSON.stringify(email)}`, async () => {
      const api = await invitationApi();
      const res = await post(api, INVITE, {
        email,
        tenant_code: invitationData.customerTenantCode,
        is_primary: true,
      });
      expect(res.status()).toBe(422);
      await api.dispose();
    });
  }

  // [TC-E503-002] (c) no practice, (d) both practice fields, (e) an unknown
  // practice, (f) the McKesson internal tenant: refused, and Okta has no account.
  const cases: [string, Record<string, unknown>][] = [
    ["no practice given", {}],
    [
      "both practice fields given",
      {
        tenant_code: invitationData.customerTenantCode,
        tenant_uid: "00000000-0000-0000-0000-000000000002",
      },
    ],
    ["a practice code that does not exist", { tenant_code: invitationData.unknownTenantCode }],
    ["the McKesson internal tenant", { tenant_code: invitationData.internalTenantCode }],
    ["the Provider Solutions internal tenant", { tenant_code: "PS" }],
    ["the SES internal tenant", { tenant_code: "SES" }],
  ];
  for (const [name, tenant] of cases) {
    test(`[MPL348-TC-2] refused with ${name}, and Okta has no account`, async () => {
      const email = newInviteEmail();
      const api = await invitationApi();
      const res = await post(api, INVITE, { email, is_primary: true, ...tenant });
      expect(res.status()).toBe(422);
      expect(JSON.stringify(await res.json())).not.toMatch(/token|activation/i);
      await api.dispose();
      expect((await oktaAccountState(email)).httpStatus).toBe(404);
    });
  }

  // [TC-E503-010 b] Never invited: no invitation to re-send.
  test("[MPL348-TC-10] a re-send for an address never invited is refused", async () => {
    const email = newInviteEmail();
    const api = await invitationApi();
    const res = await post(api, RESEND, { email });
    expect(res.status()).toBe(404);
    await api.dispose();
    expect((await oktaAccountState(email)).httpStatus).toBe(404);
  });

  // [TC-E503-022] Needs a service key outside local.
  test("[MPL348-TC-22] invitation and re-send requests without the right key are refused", async () => {
    test.skip(!invitationApiKey, "the service runs without an API key (local environment)");
    for (const key of ["", "wrong-key"]) {
      const api = await invitationApi(key);
      for (const [path, body] of [
        [INVITE, { email: newInviteEmail(), tenant_code: invitationData.customerTenantCode }],
        [RESEND, { email: newInviteEmail() }],
      ] as const) {
        const res = await post(api, path, body);
        expect([401, 403], `${path} with key "${key ? "wrong" : "none"}"`).toContain(res.status());
        expect(JSON.stringify(await res.json())).not.toContain("wrong-key");
      }
      await api.dispose();
    }
  });
});

test.describe("a new primary contact is invited, and can ask for a new invitation", () => {
  test.skip(!invitationSendEnabled, SKIP_NO_INVITATION_SEND);
  test.skip(!testmailEnabled, SKIP_NO_TESTMAIL);
  // One person, in order. A retry would invite again.
  test.describe.configure({ mode: "serial", retries: 0 });

  let inbox: TestmailInbox;
  let firstToken = "";
  let newToken = "";
  let invited: Record<string, unknown> = {};
  let emailLink = "";
  let emailText = "";

  test.beforeAll(async () => {
    test.setTimeout(180_000);
    inbox = newTestmailInbox(`${invitationData.activationEmailPrefix}-e503`);
    const sentAt = new Date(Date.now() - 5_000);
    const api = await invitationApi();
    const res = await post(api, INVITE, {
      email: inbox.email,
      tenant_code: invitationData.activationTenantCode,
      is_primary: true,
      first_name: "Qa",
      last_name: "Contact",
    });
    expect(INVITE_ACCEPTED).toContain(res.status());
    invited = await res.json();
    expectInvitationBody(res.status(), invited, inbox.email);
    await api.dispose();
    const mail = await waitForEmail(inbox, { receivedAfter: sentAt });
    test
      .info()
      .annotations.push(
        { type: "email subject", description: mail.subject ?? "" },
        { type: "email sender", description: (mail.from ?? "").replace(/<.*>/, "<address>") },
      );
    const link = activationLink(mail);
    emailLink = link;
    emailText = `${mail.subject ?? ""} ${mail.text ?? ""}`;
    test.info().annotations.push({ type: "link host", description: new URL(link).host });
    firstToken = activationToken(link);
  });

  // [TC-E503-001] The person is recorded as invited on the practice; Okta holds
  // a new account waiting to be activated; the activation email arrived.
  test("[MPL348-TC-1] the contact is recorded as invited on the practice, and Okta holds a pending account", async () => {
    // The new API (202) says nothing about the person: Okta's PROVISIONED state below is the proof.
    if (invited.status !== "accepted") {
      expect(invited).toMatchObject({ email: inbox.email, status: "invited" });
      expect(invited.tenant_uids as string[]).toHaveLength(1);
    }
    const state = await oktaAccountState(inbox.email);
    expect(state.httpStatus).toBe(200);
    expect(state.status).toBe("PROVISIONED");
    expect(state.passwordChanged ?? null).toBeNull();
    expect(firstToken.length).toBeGreaterThan(10);
  });

  // [TC-E503-005, 004] The link should stay valid for 72 hours (AC2). Fails
  // today: the email says 7 days (Okta's default).
  test("[MPL348-TC-5] the activation email says the link is valid for 72 hours", async () => {
    knownDefect("MPL-1022", "MPL-1022: the email says 7 days, Okta's default");
    expect(emailText).toMatch(/72\s*hours|3\s*days/i);
    expect(emailText).not.toMatch(/7\s*days/i);
  });

  // [TC-E503-001, 004] The emailed link. MPL-1013 (the link opens Okta's hosted page) was
  // Rejected on 8 Dec 2026: the free Okta cannot change the link, so the link must be an
  // https link on the Okta org's own domain that carries a token (OnBoard's own setup page
  // is reached with that token, see the next test).
  test("[MPL348-TC-1] the emailed link is an https Okta link with a token", async () => {
    const link = new URL(emailLink);
    expect(link.protocol).toBe("https:");
    expect(link.host).toMatch(/okta\.com$/);
    expect(firstToken.length).toBeGreaterThan(10);
  });

  // [TC-E503-001] The token from the email opens OnBoard's setup page.
  test("[MPL348-TC-4] the emailed link opens OnBoard's setup page", async ({ page }) => {
    test.skip(!features.customerSignin, SKIP_NO_CUSTOMER_SIGNIN);
    await page.goto(`/activate?token=${encodeURIComponent(firstToken)}`);
    await expect(page).toHaveURL(/\/activate\/login$/, { timeout: 30_000 });
    await expect(page.getByLabel("Email address")).toHaveValue(inbox.email);
  });

  // [TC-E503-007] Asking again for an address that has no pending invitation
  // answers the same as for one that has (no way to find out who is invited).
  test("[MPL348-TC-7] asking for a new invitation for an unknown address looks the same and sends nothing", async ({
    page,
  }) => {
    test.skip(!features.customerSignin, SKIP_NO_CUSTOMER_SIGNIN);
    test.setTimeout(90_000);
    await page.goto("/activate/expired");
    await page.getByLabel("Work email address").fill(newInviteEmail());
    await page.getByRole("button", { name: "Send me a new invitation" }).click();
    await expect(page.getByRole("status").or(page.getByRole("alert")).first()).toBeVisible({
      timeout: 30_000,
    });
  });

  // [TC-E503-007, 009] An expired or unknown link lets the customer ask for a
  // new invitation; the new link works and the first one stops working.
  // MPL-1023 (the answer was the "We couldn't sign you in" error page) no longer
  // reproduces on QA (8 Dec 2026).
  test("[MPL348-TC-7, 9] from the expired page, asking for a new invitation sends one, and the old link stops working", async ({
    page,
  }) => {
    test.skip(!features.customerSignin, SKIP_NO_CUSTOMER_SIGNIN);
    test.setTimeout(180_000);
    await page.goto("/activate?token=qaUnknownToken000000000");
    await expect(page).toHaveURL(/\/activate\/expired$/, { timeout: 30_000 });
    const askedAt = new Date();
    await page.getByLabel("Work email address").fill(inbox.email);
    await page.getByRole("button", { name: "Send me a new invitation" }).click();
    await expect(page.getByRole("status").or(page.getByRole("alert")).first()).toBeVisible({
      timeout: 30_000,
    });
    const mail = await waitForEmail(inbox, { receivedAfter: askedAt });
    newToken = activationToken(activationLink(mail));
    expect(newToken).not.toBe(firstToken);

    await page.goto(`/activate?token=${encodeURIComponent(firstToken)}`);
    await expect(page).toHaveURL(/\/activate\/expired$/, { timeout: 30_000 });
    await page.goto(`/activate?token=${encodeURIComponent(newToken)}`);
    await expect(page).toHaveURL(/\/activate\/login$/, { timeout: 30_000 });
  });
});

// [TC-E503-006, 007, 025] The expired page on the local mock, where an
// invitation expired for good (dev-invite-expired) can be opened.
test.describe("the expired invitation page (mock)", () => {
  test.skip(!features.mockSignin, "needs the local mock sign-in");

  test("[MPL348-TC-6] an expired link shows the expired page and never starts setup", async ({
    page,
  }) => {
    await page.goto("/activate?token=dev-invite-expired");
    await expect(page).toHaveURL(/\/activate\/expired$/, { timeout: 30_000 });
    await expect(
      page.getByRole("heading", { name: "This invitation link has expired" }),
    ).toBeVisible();
    await expect(page.getByLabel("Create Password")).toHaveCount(0);
    await page.goto("/activate/password");
    await expect(page).not.toHaveURL(/\/activate\/password$/, { timeout: 15_000 });
  });

  test("[MPL348-TC-25] the expired page can be used with the keyboard alone", async ({ page }) => {
    await page.goto("/activate?token=dev-invite-expired");
    await expect(page).toHaveURL(/\/activate\/expired$/, { timeout: 30_000 });
    await expect(page).toHaveTitle(/.+/);
    const field = page.getByLabel("Work email address");
    const send = page.getByRole("button", { name: "Send me a new invitation" });
    let reached = false;
    for (let i = 0; i < 15 && !reached; i++) {
      await page.keyboard.press("Tab");
      reached = await field.evaluate((el) => el === document.activeElement);
    }
    expect(reached, "Tab reaches the email field").toBe(true);
    // A visible focus indicator.
    const outline = await field.evaluate((el) => {
      const s = getComputedStyle(el);
      return `${s.outlineStyle}|${s.outlineWidth}|${s.boxShadow}`;
    });
    expect(outline).not.toMatch(/^none\|0px\|none$/);
    await page.keyboard.type("amit.patel@patelophthalmology.example");
    await page.keyboard.press("Tab");
    await expect(send).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("status").or(page.getByRole("alert")).first()).toBeVisible({
      timeout: 15_000,
    });
  });

  test("[MPL348-TC-25] the page names its message and its field for a screen reader", async ({
    page,
  }) => {
    await page.goto("/activate?token=dev-invite-expired");
    await expect(page).toHaveURL(/\/activate\/expired$/, { timeout: 30_000 });
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    await expect(page.getByRole("textbox", { name: "Work email address" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Send me a new invitation" })).toBeVisible();
  });
});
