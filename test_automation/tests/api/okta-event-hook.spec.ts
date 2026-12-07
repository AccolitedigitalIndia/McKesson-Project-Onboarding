import { expect, test } from "@playwright/test";
import { newApiContext } from "../../support/fixtures";
import { environment } from "../../support/test-data";

// The Okta event hook on bff-customer: GET (Okta's one-time verification) and
// POST (event batches) on /webhooks/okta/events. Okta sends the hook's
// "Authentication secret" in a header; a call without it, or with a wrong one,
// must never be processed (MPL-344 TC-AC4-13, TC-AC4-01).
//
// On a deployed target the secret is configured, so a missing or wrong one
// answers 401. Locally Playwright starts the API without OKTA_EVENT_HOOK_SECRET,
// and the route then refuses every call with 503 ("not configured").
// The real secret is never used here, so nothing is ever processed.

const HOOK = "/webhooks/okta/events";
const REFUSED = environment.startServers ? 503 : 401;

const EVENT = {
  data: {
    events: [
      {
        eventType: "user.lifecycle.suspend",
        uuid: "qa-e2e-event-0001",
        outcome: { result: "SUCCESS" },
        target: [{ type: "User", id: "00uQAE2E000000000000" }],
      },
    ],
  },
};

test.describe("Okta event hook: calls without the right secret are refused", () => {
  const cases: [string, Record<string, string>][] = [
    ["no secret", {}],
    ["a wrong Authorization header", { Authorization: "wrong-secret" }],
    ["a wrong X-Okta-Hook-Secret header", { "X-Okta-Hook-Secret": "wrong-secret" }],
  ];

  for (const [name, headers] of cases) {
    test(`an event batch with ${name} is refused`, async () => {
      const api = await newApiContext();
      const res = await api.post(HOOK, { data: EVENT, headers });
      expect(res.status()).toBe(REFUSED);
      // The refusal never echoes what was sent.
      expect(await res.text()).not.toContain("wrong-secret");
      await api.dispose();
    });
  }

  test("Okta's verification request without the secret is refused", async () => {
    const api = await newApiContext();
    const res = await api.get(HOOK, {
      headers: { "x-okta-verification-challenge": "qa-e2e-challenge" },
    });
    expect(res.status()).toBe(REFUSED);
    expect(await res.text()).not.toContain("qa-e2e-challenge");
    await api.dispose();
  });

  test("a malformed body without the secret is refused before it is read", async () => {
    const api = await newApiContext();
    const res = await api.post(HOOK, {
      data: "{not json",
      headers: { "Content-Type": "application/json" },
    });
    expect(res.status()).toBe(REFUSED);
    await api.dispose();
  });
});
