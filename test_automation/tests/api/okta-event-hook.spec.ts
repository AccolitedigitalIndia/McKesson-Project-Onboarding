import { config } from "../../support/config";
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
    test(`[MPL348-TC-15] an event batch with ${name} is refused`, async () => {
      const api = await newApiContext();
      const res = await api.post(HOOK, { data: EVENT, headers });
      expect(res.status()).toBe(REFUSED);
      // The refusal never echoes what was sent.
      expect(await res.text()).not.toContain("wrong-secret");
      await api.dispose();
    });
  }

  test("[MPL348-TC-15] Okta's verification request without the secret is refused", async () => {
    const api = await newApiContext();
    const res = await api.get(HOOK, {
      headers: { "x-okta-verification-challenge": "qa-e2e-challenge" },
    });
    expect(res.status()).toBe(REFUSED);
    expect(await res.text()).not.toContain("qa-e2e-challenge");
    await api.dispose();
  });

  test("[MPL348-TC-15] a malformed body without the secret is refused before it is read", async () => {
    const api = await newApiContext();
    const res = await api.post(HOOK, {
      data: "{not json",
      headers: { "Content-Type": "application/json" },
    });
    expect(res.status()).toBe(REFUSED);
    await api.dispose();
  });
});

// With the hook's real secret (E2E_OKTA_HOOK_SECRET, never stored): email results that are
// not bounces, and a bounce for an address nobody invited, are accepted and change nothing.
// Okta must always get 200 back, or it retries (MPL-348 TC-E503-013).
const hookSecret = config.okta.hookSecret;

test.describe("Okta event hook: email results that are not a pending bounce change nothing", () => {
  test.skip(!hookSecret, "needs the hook secret: set E2E_OKTA_HOOK_SECRET");

  const results: [string, Record<string, string>][] = [
    ["delivered", { result: "SUCCESS" }],
    ["deferred", { result: "FAILURE", reason: "deferred" }],
    ["dropped", { result: "FAILURE", reason: "dropped" }],
    ["a bounce for an address nobody invited", { result: "FAILURE", reason: "bounce" }],
  ];
  for (const [name, outcome] of results) {
    test(`[MPL348-TC-13] ${name} is accepted with a 200`, async () => {
      const api = await newApiContext();
      const res = await api.post(HOOK, {
        headers: { Authorization: hookSecret! },
        data: {
          data: {
            events: [
              {
                eventType: "system.email.delivery",
                uuid: crypto.randomUUID(),
                published: new Date().toISOString(),
                outcome,
                target: [{ id: "nobody.e503@example.invalid", type: "User" }],
              },
            ],
          },
        },
      });
      expect(res.status()).toBe(200);
      await api.dispose();
    });
  }
});
