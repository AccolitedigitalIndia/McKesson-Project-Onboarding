import { createActiveCustomer, type RealCustomer } from "../../support/customer";
import { expect, request, test, type APIRequestContext, type Page } from "@playwright/test";
import { enterEmail } from "../../support/signin";
import { environment, invitationApiKey, invitationEnabled, invitationSendEnabled } from "../../support/test-data";
import { SKIP_NO_TESTMAIL, testmailEnabled } from "../../support/testmail";

// MPL-344 AC4 / MPL344-D1: OnBoard follows what happens to a customer in Okta. A real active customer
// is suspended in Okta (admin API) and OnBoard has to stop letting them sign in; unsuspended, it has
// to let them in again. Seen from the sign-in page: the password step opens for an active customer
// and not for a disabled one. The hook delivery is asynchronous, so each check polls.
//
// Needs a deployed target, OKTA_ADMIN_API_TOKEN, E2E_INVITATION_SEND=true and a testmail inbox; the
// Okta event hook on that target must be subscribed to user.lifecycle.suspend and .unsuspend.
// Uses one Okta user slot (removed by the clean-up like every other test user).

const ORG = (process.env.OKTA_ORG_URL ?? "https://integrator-9693938.okta.com").replace(/\/+$/, "");
const TOKEN = process.env.OKTA_ADMIN_API_TOKEN ?? "";

async function okta(): Promise<APIRequestContext> {
  return request.newContext({
    baseURL: ORG,
    extraHTTPHeaders: { Authorization: `SSWS ${TOKEN}`, Accept: "application/json" },
  });
}

/** Does the sign-in page open the password step for this address? */
async function opensPasswordStep(page: Page, email: string): Promise<boolean> {
  await page.goto("/login");
  await enterEmail(page, email);
  // The password step opens within a few seconds for an active customer; any other answer
  // (not found, a message, the error page) never reaches it.
  return page
    .waitForURL(/\/login\/password$/, { timeout: 15_000 })
    .then(() => true)
    .catch(() => false);
}

test.describe("Okta lifecycle events reach OnBoard (MPL344-D1)", () => {
  test.describe.configure({ mode: "serial" });
  test.skip(
    environment.startServers || !TOKEN || !invitationEnabled || !invitationApiKey || !invitationSendEnabled,
    "needs a deployed target, OKTA_ADMIN_API_TOKEN, the invitation API key and E2E_INVITATION_SEND=true",
  );
  test.skip(!testmailEnabled, SKIP_NO_TESTMAIL);

  let customer: RealCustomer;
  let oktaId = "";

  test.beforeAll(async ({ browser }) => {
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
    const page = await ctx.newPage();
    try {
      customer = await createActiveCustomer(page, "m344sync");
    } finally {
      await ctx.close();
    }
    const api = await okta();
    const res = await api.get(`/api/v1/users/${encodeURIComponent(customer.email)}`);
    expect(res.status()).toBe(200);
    oktaId = ((await res.json()) as { id: string }).id;
    await api.dispose();
  });

  test("[MPL344-TC-AC4-18] an active customer reaches the password step", async ({ page }) => {
    expect(await opensPasswordStep(page, customer.email)).toBe(true);
  });

  test("[MPL344-TC-AC4-03] a customer suspended in Okta can no longer start a sign-in in OnBoard", async ({ page }) => {
    const api = await okta();
    const res = await api.post(`/api/v1/users/${oktaId}/lifecycle/suspend`);
    expect(res.status()).toBe(200);
    await api.dispose();
    await expect
      .poll(async () => opensPasswordStep(page, customer.email), {
        timeout: 90_000,
        intervals: [5_000],
        message: "OnBoard should disable the customer after Okta's suspend event",
      })
      .toBe(false);
  });

  test("[MPL344-TC-AC4-04] the same customer unsuspended in Okta can sign in again", async ({ page }) => {
    const api = await okta();
    const res = await api.post(`/api/v1/users/${oktaId}/lifecycle/unsuspend`);
    expect(res.status()).toBe(200);
    await api.dispose();
    await expect
      .poll(async () => opensPasswordStep(page, customer.email), {
        timeout: 90_000,
        intervals: [5_000],
        message: "OnBoard should enable the customer again after Okta's unsuspend event",
      })
      .toBe(true);
  });
});
