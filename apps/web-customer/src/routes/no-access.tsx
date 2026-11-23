import { createRoute, useNavigate } from "@tanstack/react-router";
import { AppCard, AppPageShell } from "../components/app/AppPageShell";
import { SignInButton } from "../components/signin/controls";
import { NO_ACCESS_SCREEN } from "../content/signinCopy";
import { useCurrentUser } from "../hooks/useCurrentUser";
import { authProvider } from "../lib/auth";
import { ME_QUERY_KEY } from "../lib/me";
import { queryClient } from "../lib/queryClient";
import { Route as rootRoute } from "./__root";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/no-access",
  component: NoAccessPage,
});

// Signed in with Okta, but the account is not linked to a customer yet.
// Same shell and card as the other signed-in screens (0.5, 3.13).
function NoAccessPage() {
  const { user } = useCurrentUser();
  const navigate = useNavigate();

  function retry() {
    // /me is cached for the session; drop it so the link is looked up again.
    queryClient.removeQueries({ queryKey: ME_QUERY_KEY });
    void navigate({ to: "/" });
  }

  return (
    <AppPageShell>
      <AppCard>
        <h1 className="text-2xl font-medium leading-8">{NO_ACCESS_SCREEN.title}</h1>
        <p className="text-slate-80 text-sm leading-6">{NO_ACCESS_SCREEN.body(user?.email)}</p>
        <div className="flex w-full flex-col gap-3">
          <SignInButton onClick={retry}>{NO_ACCESS_SCREEN.checkAgain}</SignInButton>
          <SignInButton variant="secondary" onClick={() => void authProvider.signOut()}>
            {NO_ACCESS_SCREEN.signOut}
          </SignInButton>
        </div>
      </AppCard>
    </AppPageShell>
  );
}
