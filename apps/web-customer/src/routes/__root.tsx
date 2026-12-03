import { WEB_ENV } from "@onboard/api-types";
import { createRootRoute, Outlet, redirect, useRouterState } from "@tanstack/react-router";
import { SessionTimeoutWarning } from "../components/app/SessionTimeoutWarning";
import { SignedInStatusPage } from "../components/app/SignedInStatusPage";
import { toUserMessage } from "../components/common/ErrorFallback";
import { ERROR_PAGE, NOT_FOUND_PAGE } from "../content/signinCopy";
import { Button, ButtonLink } from "@onboard/ui";
import { useSessionTimeout } from "../hooks/session/useSessionTimeout";
import { authProvider } from "../lib/auth";
import { isPublicPath, monitorsSession } from "../lib/publicPaths";

// 1.9a/1.9b: warn before the idle timeout, then sign out to the signed-out screen.
function SessionTimeout() {
  const path = useRouterState({ select: (s) => s.location.pathname });
  // Also on the legal pages: a signed-in customer reading the terms keeps the
  // expiry warning and keep-alive. Not on the sign-in flows (no session yet).
  const enabled =
    WEB_ENV.authProvider === "bff" && authProvider.isAuthenticated() && monitorsSession(path);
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
