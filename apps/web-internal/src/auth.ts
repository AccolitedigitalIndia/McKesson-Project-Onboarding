import { createBffAuthProvider } from "@lasso/auth";
import { API_PATHS } from "@lasso/api-types";

// Staff sign in through bff-internal, which runs the Okta code exchange and
// keeps the tokens server-side. The browser only holds an HttpOnly session
// cookie; the Vite dev proxy (vite.config.ts) makes these routes same-origin.
export const authProvider = createBffAuthProvider({
  loginPath: API_PATHS.authLogin,
  logoutPath: API_PATHS.authLogout,
  mePath: API_PATHS.authMe,
  postLogoutPath: "/login",
});
