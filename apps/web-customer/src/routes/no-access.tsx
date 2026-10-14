import { createRoute, useNavigate } from "@tanstack/react-router";
import { Route as rootRoute } from "./__root";
import { authProvider } from "../lib/auth";
import { ME_QUERY_KEY } from "../lib/me";
import { queryClient } from "../lib/queryClient";
import { useCurrentUser } from "../hooks/useCurrentUser";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/no-access",
  component: NoAccessPage,
});

// Signed in with Okta, but the account is not linked to a customer yet.
function NoAccessPage() {
  const { user } = useCurrentUser();
  const navigate = useNavigate();

  function retry() {
    // /me is cached for the session; drop it so the link is looked up again.
    queryClient.removeQueries({ queryKey: ME_QUERY_KEY });
    void navigate({ to: "/" });
  }

  return (
    <div className="mx-auto mt-20 max-w-md p-6 text-center">
      <h1 className="text-text-primary mb-2 text-xl font-semibold">No customer account linked</h1>
      <p className="text-text-secondary mb-6 text-sm">
        {user?.email ? `${user.email} is` : "Your account is"} not linked to a customer yet. Please
        contact your McKesson representative to be added.
      </p>
      <div className="flex justify-center gap-3">
        <button
          type="button"
          onClick={retry}
          className="rounded-button bg-cta text-cta-text hover:bg-cta-hover cursor-pointer px-6 py-3 font-bold transition-colors duration-150"
        >
          Check again
        </button>
        <button
          type="button"
          onClick={() => authProvider.signOut()}
          className="rounded-button border-border text-text-primary cursor-pointer border px-6 py-3 font-semibold"
        >
          Sign out
        </button>
      </div>
    </div>
  );
}
