import { WEB_ENV } from "@lasso/api-types";
import { createRootRoute, Outlet, redirect, useRouterState } from "@tanstack/react-router";
import { SessionTimeoutWarning } from "../components/app/SessionTimeoutWarning";
import { ErrorFallback } from "../components/common/ErrorFallback";
import { useSessionTimeout } from "../hooks/session/useSessionTimeout";
import { authProvider } from "../lib/auth";

// The sign-in screens (/login/*), activation (/activate/*), password recovery
// (/forgot-password/*, /reset-password/*) and /auth/callback must stay
// reachable while signed out.
function isPublicPath(path: string): boolean {
  return (
    path === "/login" ||
    path.startsWith("/login/") ||
    path === "/activate" ||
    path.startsWith("/activate/") ||
    path === "/forgot-password" ||
    path.startsWith("/forgot-password/") ||
    path === "/reset-password" ||
    path.startsWith("/reset-password/") ||
    path === "/auth/callback"
  );
}

// 1.9a/1.9b: warn before the idle timeout, then sign out to the signed-out screen.
function SessionTimeout() {
  const path = useRouterState({ select: (s) => s.location.pathname });
  const enabled =
    WEB_ENV.authProvider === "bff" && authProvider.isAuthenticated() && !isPublicPath(path);
  const toSignedOut = () => authProvider.signOut("/login/signed-out");
  const { state, stayActive } = useSessionTimeout(enabled, toSignedOut);
  if (!enabled || state.phase !== "warning") return null;
  return (
    <SessionTimeoutWarning
      secondsLeft={state.secondsLeft}
      onStay={stayActive}
      onSignOut={toSignedOut}
    />
  );
}

export const Route = createRootRoute({
  beforeLoad({ location }) {
    if (!authProvider.isAuthenticated() && !isPublicPath(location.pathname)) {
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
    return (
      <>
        <Outlet />
        <SessionTimeout />
      </>
    );
  },
  notFoundComponent: function NotFound() {
    return (
      <div className="bg-page-bg flex min-h-screen items-center justify-center">
        <p className="text-text-secondary text-base">Page not found.</p>
      </div>
    );
  },
});
