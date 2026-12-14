import { createRoute, useNavigate } from "@tanstack/react-router";
import { SignedInStatusPage } from "../components/app/SignedInStatusPage";
import { NO_ACCESS_SCREEN } from "../content/signinCopy";
import { useCurrentUser } from "../hooks/useCurrentUser";
import { authProvider } from "../lib/auth";
import { ME_QUERY_KEY } from "../lib/me";
import { queryClient } from "../lib/queryClient";
import { Route as rootRoute } from "./__root";
import { Button, TextButton } from "@mckesson/ui";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/no-access",
  component: NoAccessPage,
});

// Signed in with Okta, but the account is not linked to a customer yet.
// The signed-in message page (StatusPage, Figma 2533:3995).
function NoAccessPage() {
  const { user } = useCurrentUser();
  const navigate = useNavigate();

  function retry() {
    // /me is cached for the session; drop it so the link is looked up again.
    queryClient.removeQueries({ queryKey: ME_QUERY_KEY });
    void navigate({ to: "/" });
  }

  return (
    <SignedInStatusPage
      title={NO_ACCESS_SCREEN.title}
      description={NO_ACCESS_SCREEN.body(user?.email)}
    >
      <Button fullWidth onClick={retry}>
        {NO_ACCESS_SCREEN.checkAgain}
      </Button>
      <TextButton chevron="right" onClick={() => void authProvider.signOut()}>
        {NO_ACCESS_SCREEN.signOut}
      </TextButton>
    </SignedInStatusPage>
  );
}
