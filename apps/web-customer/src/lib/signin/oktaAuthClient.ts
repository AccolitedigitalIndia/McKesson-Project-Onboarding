/**
 * Lazy okta-auth-js client for the browser sign-in transport. Public values
 * only (issuer, client id). Tokens are never requested in this flow, so token
 * storage and auto-renew are off.
 */

import { WEB_ENV } from "@mckesson/api-types";
import { OktaAuth } from "@okta/okta-auth-js";

let client: OktaAuth | undefined;

export function getOktaAuthClient(): OktaAuth {
  if (client) return client;
  const issuer = WEB_ENV.oktaIssuer;
  const clientId = WEB_ENV.oktaClientId;
  if (!issuer || !clientId) {
    throw new Error("okta_js sign-in needs VITE_OKTA_ISSUER and VITE_OKTA_CLIENT_ID to be set");
  }
  client = new OktaAuth({
    issuer,
    clientId,
    redirectUri: `${window.location.origin}/auth/callback`,
    tokenManager: { autoRenew: false, autoRemove: false },
    services: { autoRenew: false, autoRemove: false, syncStorage: false },
  });
  return client;
}
