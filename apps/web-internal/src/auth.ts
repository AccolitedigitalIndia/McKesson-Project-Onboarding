import { createOktaAuthProvider } from "@lasso/auth";
import { WEB_ENV } from "@lasso/api-types";

// SSO: staff already hold an Okta session, so the redirect to Okta returns
// immediately with a code and no password prompt.
export const authProvider = createOktaAuthProvider({
  get issuer() {
    return WEB_ENV.oktaIssuer;
  },
  get clientId() {
    return WEB_ENV.oktaClientId;
  },
  redirectUri: `${window.location.origin}/auth/callback`,
  postLogoutRedirectUri: `${window.location.origin}/login`,
});
