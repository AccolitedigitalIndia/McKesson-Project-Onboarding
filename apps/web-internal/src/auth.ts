import { createBffAuthProvider } from "@mckesson/auth";
import { API_PATHS } from "@mckesson/api-types";
import { STAFF_LINKS } from "./lib/config";
import { queryClient } from "./lib/queryClient";

// Staff sign in through bff-internal, which runs the Okta code exchange (or,
// locally, the mock McKesson federation) and keeps the tokens server-side. The
// browser only holds an HttpOnly session cookie; the Vite dev proxy
// (vite.config.ts) makes these routes same-origin. After sign-out the user
// lands on the shared email screen, which lives in the customer app.
export const authProvider = createBffAuthProvider({
  loginPath: API_PATHS.authLogin,
  logoutPath: API_PATHS.authLogout,
  mePath: API_PATHS.authMe,
  postLogoutPath: STAFF_LINKS.signIn,
  onSignOut: () => queryClient.clear(),
});
