import { createRootRoute, Outlet, redirect } from "@tanstack/react-router";
import { ErrorFallback } from "../components/common/ErrorFallback";
import { authProvider } from "../lib/auth";

export const Route = createRootRoute({
  beforeLoad({ location }) {
    // /auth/callback must stay reachable while logged out — it is where the
    // user lands from Okta, before any token exists.
    const isPublic = location.pathname === "/login" || location.pathname === "/auth/callback";
    if (!authProvider.isAuthenticated() && !isPublic) {
      throw redirect({ to: "/login" });
    }
  },
  errorComponent: function RootError({ error, reset }) {
    return (
      <div className="mx-auto mt-20 max-w-md p-6">
        <ErrorFallback error={error} onRetry={reset} />
      </div>
    );
  },
  component: function RootLayout() {
    return <Outlet />;
  },
  notFoundComponent: function NotFound() {
    return (
      <div className="bg-page-bg flex min-h-screen items-center justify-center">
        <p className="text-text-secondary text-base">Page not found.</p>
      </div>
    );
  },
});
