import { createBffAuthProvider } from "@mckesson/auth";
import { API_PATHS } from "@mckesson/api-types";
import { queryClient } from "../queryClient";

// Customers sign in through bff-customer, which runs the Okta code exchange and
// keeps the tokens server-side. The browser only holds an HttpOnly session
// cookie; the Vite dev proxy (vite.config.ts) makes these routes same-origin.
export const bffAuthProvider = createBffAuthProvider({
  loginPath: API_PATHS.authLogin,
  logoutPath: API_PATHS.authLogout,
  mePath: API_PATHS.authMe,
  postLogoutPath: "/login",
  onSignOut: () => queryClient.clear(),
});
