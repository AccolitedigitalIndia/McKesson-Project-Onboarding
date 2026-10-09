import { createOktaAuthProvider } from "@lasso/auth";
import { WEB_ENV } from "@lasso/api-types";
import { queryClient } from "../queryClient";

// Config is read lazily inside the provider's first call, but the origin-based
// URIs are cheap to compute eagerly.
export const oktaAuthProvider = createOktaAuthProvider({
  get issuer() {
    return WEB_ENV.oktaIssuer;
  },
  get clientId() {
    return WEB_ENV.oktaClientId;
  },
  redirectUri: `${window.location.origin}/auth/callback`,
  postLogoutRedirectUri: `${window.location.origin}/login`,
  onSignOut: () => queryClient.clear(),
});
