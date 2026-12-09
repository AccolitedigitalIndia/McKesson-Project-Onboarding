import { OktaAuth, type HttpRequestClient } from "@okta/okta-auth-js";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The REAL auth-js builds the /interact request; only the network is faked. This proves what
// reaches Okta (auth-js drops a falsy maxAge from the request, so the value matters).
const ISSUER = "https://example.okta.com/oauth2/default";
const sent: { url: string; body: string }[] = [];

const fakeHttp: HttpRequestClient = (_method, url, { data } = {}) => {
  sent.push({ url, body: typeof data === "string" ? data : JSON.stringify(data ?? {}) });
  const wellKnown = url.includes("/.well-known/");
  const interact = url.includes("/interact");
  const body = wellKnown
    ? {
        issuer: ISSUER,
        authorization_endpoint: `${ISSUER}/v1/authorize`,
        token_endpoint: `${ISSUER}/v1/token`,
        jwks_uri: `${ISSUER}/v1/keys`,
        grant_types_supported: ["authorization_code", "interaction_code"],
        code_challenge_methods_supported: ["S256"],
      }
    : interact
      ? { interaction_handle: "handle-1" }
      : { error: "stop" };
  return Promise.resolve({
    status: wellKnown || interact ? 200 : 400,
    responseText: JSON.stringify(body),
    responseType: "json",
    responseJSON: body,
    headers: {},
  });
};

// One request parameter, whether auth-js sent the body form-encoded or as JSON.
function param(body: string, name: string): unknown {
  const trimmed = body.trim();
  if (trimmed.startsWith("{")) return (JSON.parse(trimmed) as Record<string, unknown>)[name];
  return new URLSearchParams(trimmed).get(name) ?? undefined;
}

const client = vi.hoisted(() => ({ current: undefined as unknown }));
vi.mock("../../../lib/signin/oktaAuthClient", () => ({
  getOktaAuthClient: () => client.current,
}));

import { idxIdentify } from "../oktaIdxTransport";

describe("idxIdentify start request", () => {
  beforeEach(() => {
    sent.length = 0;
    client.current = new OktaAuth({
      issuer: ISSUER,
      clientId: "client-1",
      redirectUri: "http://localhost/auth/callback",
      httpRequestClient: fakeHttp,
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ step: "idx", state: "state-1" }), {
          status: 200,
          headers: { "content-type": "application/json" },
        }),
      ),
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("asks Okta to authenticate again (max_age=0) on the /interact call", async () => {
    await idxIdentify("someone@mckesson.com");

    const interact = sent.find((r) => r.url.includes("/v1/interact"));
    if (!interact) throw new Error("auth-js sent no /interact request");
    expect(param(interact.body, "max_age")).toBe("0");
  });
});
