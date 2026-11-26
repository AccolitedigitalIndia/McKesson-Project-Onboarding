import { WEB_ENV } from "@lasso/api-types";
import { createRootRoute, Outlet, redirect, useRouterState } from "@tanstack/react-router";
import { SessionTimeoutWarning } from "../components/app/SessionTimeoutWarning";
import { SignedInStatusPage } from "../components/app/SignedInStatusPage";
import { toUserMessage } from "../components/common/ErrorFallback";
import { ERROR_PAGE, NOT_FOUND_PAGE } from "../content/signinCopy";
import { Button, ButtonLink } from "@lasso/ui";
import { useSessionTimeout } from "../hooks/session/useSessionTimeout";
import { authProvider } from "../lib/auth";

// The sign-in screens (/login/*), the legal pages (/legal/*), activation (/activate/*), password recovery
// (/forgot-password/*, /reset-password/*) and /auth/callback must stay
// reachable while signed out. In development, so do the design system
// gallery and its page examples (no data; production builds do not have them).
function isPublicPath(path: string): boolean {
  return (
    (import.meta.env.DEV &&
      ["/dev/design-system", "/dev/legal-page", "/dev/status-page"].includes(path)) ||
    path === "/login" ||
    path.startsWith("/login/") ||
    path.startsWith("/legal/") ||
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
      <SignedInStatusPage title={ERROR_PAGE.title} description={toUserMessage(error)}>
        <Button fullWidth onClick={reset}>
          {ERROR_PAGE.retry}
        </Button>
      </SignedInStatusPage>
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
      <SignedInStatusPage title={NOT_FOUND_PAGE.title} description={NOT_FOUND_PAGE.body}>
        <ButtonLink fullWidth to="/">
          {NOT_FOUND_PAGE.home}
        </ButtonLink>
      </SignedInStatusPage>
    );
  },
});
