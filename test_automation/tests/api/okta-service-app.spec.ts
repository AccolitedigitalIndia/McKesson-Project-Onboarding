import { expect, request, test, type APIRequestContext } from "@playwright/test";
import { oktaAccountState } from "../../support/invitation";
import {
  environment,
  invitationApiKey,
  invitationEnabled,
  newInviteEmail,
} from "../../support/test-data";

// MPL-339 (E5-01) AC3, AC5 and AC6, as far as they can be checked from outside the cluster:
// the Okta org's engine, the settings of the OAuth service app the invitation service signs in
// with (private key, client credentials, DPoP), and what Okta's System Log says about the
// service's token requests. The key vault, the logs of the service and the DPoP proofs themselves
// are not reachable from here: those cases stay manual or are covered by the okta-client unit tests.
//
// Needs OKTA_ADMIN_API_TOKEN (read access to apps and the System Log) and a deployed target.
//   E2E_OKTA_SERVICE_APP_LABEL   the service app's name in Okta (default "OAuth - Ext")
//   E2E_OKTA_SERVICE_DPOP        "true" (default) when the service runs with OKTA_DPOP_ENABLED=true
//   E2E_SERVICE_DPOP_FIXED=true  once the service answers a DPoP nonce challenge with a new client
//                                assertion (until then the nonce test is an expected failure)

const ORG = (process.env.OKTA_ORG_URL ?? "https://integrator-9693938.okta.com").replace(/\/+$/, "");
const TOKEN = process.env.OKTA_ADMIN_API_TOKEN ?? "";
const SERVICE_LABEL = process.env.E2E_OKTA_SERVICE_APP_LABEL ?? "OAuth - Ext";
const DPOP_EXPECTED = (process.env.E2E_OKTA_SERVICE_DPOP ?? "true") === "true";
const SERVICE_DPOP_FIXED = process.env.E2E_SERVICE_DPOP_FIXED === "true";
const SKIP_NO_ADMIN =
  "needs OKTA_ADMIN_API_TOKEN (an Okta admin API token) and a deployed target (E2E_ENV=testing)";

interface OktaApp {
  id: string;
  label: string;
  status: string;
  settings?: {
    oauthClient?: { grant_types?: string[]; dpop_bound_access_tokens?: boolean };
  };
  credentials?: { oauthClient?: { token_endpoint_auth_method?: string } };
}
interface LogEvent {
  published: string;
  eventType: string;
  outcome: { result: string; reason?: string | null };
  debugContext?: { debugData?: Record<string, string> };
}

async function okta(): Promise<APIRequestContext> {
  return request.newContext({
    baseURL: ORG,
    extraHTTPHeaders: { Authorization: `SSWS ${TOKEN}`, Accept: "application/json" },
  });
}

async function apps(api: APIRequestContext): Promise<OktaApp[]> {
  const res = await api.get("/api/v1/apps?limit=200");
  expect(res.status()).toBe(200);
  return (await res.json()) as OktaApp[];
}

async function serviceApp(api: APIRequestContext): Promise<OktaApp> {
  const app = (await apps(api)).find((a) => a.label === SERVICE_LABEL && a.status === "ACTIVE");
  expect(app, `an active Okta app named "${SERVICE_LABEL}"`).toBeTruthy();
  return app!;
}

/** Token events of one app since `since`, newest last. */
async function tokenEvents(api: APIRequestContext, appId: string, since: Date): Promise<LogEvent[]> {
  const res = await api.get("/api/v1/logs", {
    params: {
      since: since.toISOString(),
      limit: "200",
      sortOrder: "ASCENDING",
      // A refused request names the app as its actor, a granted one as its target.
      filter: `(target.id eq "${appId}" or actor.id eq "${appId}") and eventType sw "app.oauth2.token.grant"`,
    },
  });
  expect(res.status()).toBe(200);
  return (await res.json()) as LogEvent[];
}

// [MPL339-AC6-02] Needs nothing but the org's public discovery document.
test("[MPL339-AC6-02] the Okta org runs the Identity Engine", async () => {
  test.skip(environment.startServers, "a deployed target has a real Okta org");
  const api = await request.newContext();
  const res = await api.get(`${ORG}/.well-known/okta-organization`);
  expect(res.status()).toBe(200);
  expect(((await res.json()) as { pipeline: string }).pipeline).toBe("idx");
  await api.dispose();
});

test.describe("Okta service app: settings and token requests", () => {
  test.skip(environment.startServers || !TOKEN, SKIP_NO_ADMIN);

  test("[MPL339-AC3-09] the service app signs in with client credentials and a private key", async () => {
    const api = await okta();
    const app = await serviceApp(api);
    expect(app.settings?.oauthClient?.grant_types).toEqual(["client_credentials"]);
    expect(app.credentials?.oauthClient?.token_endpoint_auth_method).toBe("private_key_jwt");
    await api.dispose();
  });

  test("[MPL339-AC5-02] the service app's DPoP setting matches the service's OKTA_DPOP_ENABLED", async () => {
    const api = await okta();
    const app = await serviceApp(api);
    expect(app.settings?.oauthClient?.dpop_bound_access_tokens).toBe(DPOP_EXPECTED);
    await api.dispose();
  });

  test("[MPL339-AC5-02] the customer sign-in app does not require DPoP (the browser flow does not send it)", async () => {
    const api = await okta();
    const customer = (await apps(api)).find(
      (a) =>
        a.status === "ACTIVE" && a.settings?.oauthClient?.grant_types?.includes("interaction_code"),
    );
    expect(customer, "an active app with the interaction_code grant").toBeTruthy();
    expect(customer!.settings?.oauthClient?.dpop_bound_access_tokens).toBe(false);
    await api.dispose();
  });

  // The service looks an address up in Okta; that needs an access token from the service app. The
  // System Log then names the grant. Fails with a 502 while the service cannot get a token.
  test.describe("a lookup through the invitation service", () => {
    test.skip(!invitationEnabled || !invitationApiKey, "needs the invitation service and its API key");
    test("[MPL339-AC3-08, 12] an address Okta does not know answers 404 and the grant is in the System Log", async () => {
      const state = await oktaAccountState(newInviteEmail());
      expect(state.httpStatus).toBe(404);

      const api = await okta();
      const app = await serviceApp(api);
      // A cached token needs no new grant, so look at the last day, not only at this call.
      const recent = await tokenEvents(api, app.id, new Date(Date.now() - 24 * 3600_000));
      const granted = recent.find(
        (e) =>
          e.eventType === "app.oauth2.token.grant.access_token" && e.outcome.result === "SUCCESS",
      );
      expect(granted, "a successful client_credentials grant in the last 24 hours").toBeTruthy();
      expect(granted!.debugContext?.debugData?.grantType).toBe("client_credentials");
      expect(granted!.debugContext?.debugData?.requestedScopes).toContain("okta.users.manage");
      await api.dispose();
    });

    test("[MPL339-AC5-06] a DPoP nonce challenge is answered with a new client assertion, so no assertion is used twice", async () => {
      test.fail(
        !SERVICE_DPOP_FIXED,
        "MPL339-D17 (not yet raised): the service retries the token request with the same client assertion, Okta answers client_assertion_already_used",
      );
      const since = new Date();
      // A new process has no token and no nonce: the first call after a start shows it. This test
      // can only look at what the System Log recorded since the run started and in the last day.
      await oktaAccountState(newInviteEmail());
      const api = await okta();
      // Okta cannot name the app when it refuses the client (an assertion used twice), so these
      // events carry no app id: look at every refused token request of the org that is about the
      // service's assertion or proof (the browser's refresh-token refusals are another matter).
      const res = await api.get("/api/v1/logs", {
        params: {
          since: new Date(Math.min(since.getTime(), Date.now() - 24 * 3600_000)).toISOString(),
          limit: "200",
          filter: 'eventType sw "app.oauth2.token.grant" and outcome.result eq "FAILURE"',
        },
      });
      expect(res.status()).toBe(200);
      const refused = ((await res.json()) as LogEvent[])
        .map((e) => e.outcome.reason ?? "")
        .filter((r) => /^(client_assertion|invalid_dpop)/.test(r));
      expect(refused, "refused service token requests in the last 24 hours").toEqual([]);
      await api.dispose();
    });
  });
});
