import { expect, test, type APIRequestContext } from "@playwright/test";
import { clientIpFor, newApiContext } from "../../support/fixtures";
import {
  authData,
  dbEnabled,
  features,
  SKIP_NO_MOCK_AUTH,
  SKIP_NO_MOCK_SIGNIN,
  SKIP_NO_STAFF_HANDOFF,
  urls,
} from "../../support/test-data";

// Flow tests against the bff-customer HTTP API. Playwright starts the API
// (see playwright.config.ts) with mock auth on. By default there is no
// database, so the in-memory customer fixtures and demo seed are used.
//
// With E2E_DB=true the API uses the database and enforces customer links: a
// customer may only see the customer they are linked to (support/global-setup.ts
// links the demo user to the hero customer), and the customer directory is for
// McKesson staff only. Tests that differ between the two modes say so.
//
// On a deployed target (E2E_ENV=testing) there is no /auth/mock-token and no
// mock sign-in, so only the tests that need neither run there: health, the
// missing-token 401, legal documents and the CSRF check.

const HERO_ID = authData.customer.linked.customerId;
// Maps to sub user-demo, which owns the seeded onboarding sessions.
const DEMO_EMAIL = authData.customer.apiDemo.email;
// A seeded customer the demo user is not linked to in database mode.
const OTHER_CUSTOMER_ID = authData.customer.pendingInvite.customerId;

async function mockLogin(api: APIRequestContext, email = DEMO_EMAIL): Promise<string> {
  const res = await api.post("/auth/mock-token", { data: { email } });
  expect(res.status()).toBe(200);
  const body = (await res.json()) as { token: string; expires_in: number };
  expect(body.token).toBeTruthy();
  return body.token;
}

test.describe("health", () => {
  test("API reports healthy", async () => {
    const api = await newApiContext();
    const res = await api.get("/health");
    expect(res.status()).toBe(200);
    expect(await res.json()).toMatchObject({ status: "ok" });
    await api.dispose();
  });
});

test.describe("auth", () => {
  test("mock login issues a token that unlocks the hero customer profile", async () => {
    test.skip(!features.mockAuth, SKIP_NO_MOCK_AUTH);
    const api = await newApiContext();
    const token = await mockLogin(api);

    const res = await api.get(`/customer/${HERO_ID}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    expect(res.status()).toBe(200);
    await api.dispose();
  });

  test("protected routes reject requests without a token", async () => {
    const api = await newApiContext();
    const res = await api.get("/customers");
    expect(res.status()).toBe(401);
    await api.dispose();
  });
});

test.describe("customer directory", () => {
  test.skip(!features.mockAuth, SKIP_NO_MOCK_AUTH);
  let api: APIRequestContext;
  let headers: Record<string, string>;

  test.beforeAll(async () => {
    api = await newApiContext();
    headers = { Authorization: `Bearer ${await mockLogin(api)}` };
  });

  test.afterAll(async () => {
    await api.dispose();
  });

  test("lists the seeded customers including the hero customer", async () => {
    test.skip(dbEnabled, "database mode: the directory is staff-only (see the 403 test)");
    const res = await api.get("/customers", { headers });
    expect(res.status()).toBe(200);
    const customers = (await res.json()) as Array<{ id: string; archetype: string }>;
    expect(customers.length).toBeGreaterThanOrEqual(5);
    const hero = customers.find((c) => c.id === HERO_ID);
    expect(hero?.archetype).toBe("independent_pharmacy");
  });

  test("returns the hero customer profile", async () => {
    const res = await api.get(`/customer/${HERO_ID}`, { headers });
    expect(res.status()).toBe(200);
    const profile = (await res.json()) as {
      id: string;
      businessInfo: { legalName: string; dba: string };
      contacts: Array<{ role: string; firstName: string; lastName: string }>;
    };
    expect(profile.id).toBe(HERO_ID);
    expect(profile.businessInfo.dba).toBe("Patel Ophthalmology");
    expect(profile.contacts.find((c) => c.role === "primary")).toMatchObject({
      firstName: "Amit",
      lastName: "Patel",
    });
  });

  test("unknown customer id returns 404", async () => {
    const res = await api.get("/customer/cust-does-not-exist", { headers });
    expect(res.status()).toBe(404);
  });
});

test.describe("customer access (database mode)", () => {
  test.skip(!dbEnabled, "needs the database: set E2E_DB=true");

  let api: APIRequestContext;
  let headers: Record<string, string>;

  test.beforeAll(async () => {
    api = await newApiContext();
    headers = { Authorization: `Bearer ${await mockLogin(api)}` };
  });

  test.afterAll(async () => {
    await api.dispose();
  });

  test("a customer cannot list the customer directory", async () => {
    const res = await api.get("/customers", { headers });
    expect(res.status()).toBe(403);
  });

  test("a customer cannot open a customer they are not linked to", async () => {
    // 404, not 403: the API does not confirm that the customer exists.
    const res = await api.get(`/customer/${OTHER_CUSTOMER_ID}`, { headers });
    expect(res.status()).toBe(404);
  });

  test("a customer cannot save onboarding for a customer they are not linked to", async () => {
    const res = await api.post("/onboarding/save", {
      headers,
      data: { customerId: OTHER_CUSTOMER_ID, step: "intake", data: {} },
    });
    expect(res.status()).toBe(404);
  });

  test("a user with no customer link cannot open the hero customer", async () => {
    const token = await mockLogin(api, authData.customer.unlinked.email);
    const res = await api.get(`/customer/${HERO_ID}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    expect(res.status()).toBe(404);
  });
});

test.describe("onboarding flow", () => {
  test.skip(!features.mockAuth, SKIP_NO_MOCK_AUTH);
  // Serial: the steps share the hero customer's onboarding session.
  test.describe.configure({ mode: "serial" });

  let api: APIRequestContext;
  let headers: Record<string, string>;
  let submissionId: string;

  test.beforeAll(async () => {
    api = await newApiContext();
    headers = { Authorization: `Bearer ${await mockLogin(api)}` };
  });

  test.afterAll(async () => {
    await api.dispose();
  });

  test("save intake data", async () => {
    const res = await api.post("/onboarding/save", {
      headers,
      data: {
        customerId: HERO_ID,
        step: "intake",
        data: { legalName: "Patel Retina Specialists, LLC" },
      },
    });
    expect(res.status()).toBe(200);
    expect(await res.json()).toMatchObject({
      customerId: HERO_ID,
      currentStep: "review",
    });
  });

  test("submit creates a submission with status and execution-hub links", async () => {
    const res = await api.post("/onboarding/submit", {
      headers,
      data: { customerId: HERO_ID },
    });
    expect(res.status()).toBe(200);
    const body = (await res.json()) as {
      submissionId: string;
      customerId: string;
      statusUrl: string;
      executionHubUrl: string;
    };
    submissionId = body.submissionId;
    expect(submissionId).toMatch(/^sub-/);
    expect(body.customerId).toBe(HERO_ID);
    expect(body.statusUrl).toBe(`/onboarding/${submissionId}/status`);
    expect(body.executionHubUrl).toContain(`submissionId=${submissionId}`);
  });

  test("submit is idempotent for the same session", async () => {
    const res = await api.post("/onboarding/submit", {
      headers,
      data: { customerId: HERO_ID },
    });
    expect(res.status()).toBe(200);
    expect((await res.json()).submissionId).toBe(submissionId);
  });

  test("status starts at queued", async () => {
    const res = await api.get(`/onboarding/${submissionId}/status`, { headers });
    expect(res.status()).toBe(200);
    const body = (await res.json()) as {
      currentStage: string;
      stages: Array<{ id: string; status: string }>;
    };
    expect(body.currentStage).toBe("queued");
    expect(body.stages.find((s) => s.id === "queued")?.status).toBe("in_progress");
    expect(body.stages.find((s) => s.id === "activated")?.status).toBe("pending");
  });

  test("status for an unknown submission returns 404", async () => {
    const res = await api.get("/onboarding/sub-does-not-exist/status", { headers });
    expect(res.status()).toBe(404);
  });
});

test.describe("legal documents", () => {
  test("unknown slug returns 404", async () => {
    const api = await newApiContext();
    const res = await api.get("/legal/not-a-document");
    expect(res.status()).toBe(404);
    await api.dispose();
  });

  for (const slug of ["terms-of-use", "privacy-notice", "do-not-sell"]) {
    // The text comes from an external source, so it may be unavailable (503
    // with the standard error envelope) where that source can't be reached.
    test(`/legal/${slug} is public and returns a document or the error envelope`, async () => {
      const api = await newApiContext();
      const res = await api.get(`/legal/${slug}`); // no Authorization header
      expect([200, 503]).toContain(res.status());
      const body = await res.json();
      if (res.status() === 200) {
        expect(body).toMatchObject({ slug, title: expect.any(String) });
      } else {
        expect(body.error).toMatchObject({
          code: expect.any(String),
          reference: expect.any(String),
        });
      }
      await api.dispose();
    });
  }
});

test.describe("sign-in: customer and staff emails", () => {
  // Shared email step (POST /auth/signin/identify): customers continue in the
  // customer app; staff emails are handed off to the staff app. Sign-in POSTs
  // are CSRF-protected: they must come from the web app's origin.
  // Own client address per test (see support/fixtures.ts): the identify step is
  // rate-limited per client.
  const fromWebApp = () => ({
    Origin: urls.web,
    "X-Forwarded-For": clientIpFor(test.info().testId),
  });

  test("a sign-in request from another origin is refused", async () => {
    const api = await newApiContext();
    const res = await api.post("/auth/signin/identify", {
      headers: { ...fromWebApp(), Origin: "https://evil.example" },
      data: { email: authData.customer.linked.email },
    });
    expect(res.status()).toBe(403);
    await api.dispose();
  });

  test("a customer email continues to the password step", async () => {
    // The server-side gateway only: with okta_js the browser talks to Okta.
    test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);
    const api = await newApiContext();
    const res = await api.post("/auth/signin/identify", {
      headers: fromWebApp(),
      data: { email: authData.customer.linked.email },
    });
    expect(res.status()).toBe(200);
    expect(await res.json()).toMatchObject({ step: "password" });
    await api.dispose();
  });

  test("a staff email is handed off to the staff app with a login hint", async () => {
    test.skip(!features.staffHandOff, SKIP_NO_STAFF_HANDOFF);
    const api = await newApiContext();
    const email = authData.staff.admin.email;
    const res = await api.post("/auth/signin/identify", {
      headers: fromWebApp(),
      data: { email },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.step).toBe("staff");
    const target = new URL(body.redirectTo ?? body.redirect_to);
    expect(`${target.origin}${target.pathname}`).toBe(`${urls.staffWeb}/auth/login`);
    expect(target.searchParams.get("login_hint")).toBe(email);
    await api.dispose();
  });
});
