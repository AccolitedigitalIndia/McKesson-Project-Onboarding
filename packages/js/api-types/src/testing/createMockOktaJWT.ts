import type { OktaJWTClaims } from "../auth.js";

function base64url(input: string): string {
  return btoa(input).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

const DEFAULTS: OktaJWTClaims = {
  iss: "https://mock.okta.example/oauth2/default",
  sub: "user-001",
  aud: "api://default",
  exp: Math.floor(Date.now() / 1000) + 3600,
  iat: Math.floor(Date.now() / 1000),
  groups: ["onboarding:admin"],
  email: "amit.patel@patelophthal.com",
  org_id: "org-patel-001",
};

export function createMockOktaJWT(overrides?: Partial<OktaJWTClaims>): string {
  const header = { alg: "HS256", typ: "JWT" };
  const payload: OktaJWTClaims = { ...DEFAULTS, ...overrides };

  const segments = [
    base64url(JSON.stringify(header)),
    base64url(JSON.stringify(payload)),
    base64url("mock-signature"),
  ];

  return segments.join(".");
}
