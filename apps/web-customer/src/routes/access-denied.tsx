import { createRoute, useNavigate } from "@tanstack/react-router";
import { AppCard, AppPageShell } from "../components/app/AppPageShell";
import { ACCESS_DENIED_SCREEN } from "../content/accessDeniedCopy";
import { authProvider } from "../lib/auth";
import { Route as rootRoute } from "./__root";
import { Button } from "@mckesson/ui";

// `ref` is the reference of the refused request. Anything that is not a short plain token is
// dropped, so the page never prints something a link put there.
export function parseReference(search: Record<string, unknown>): { ref?: string } {
  const ref = typeof search.ref === "string" ? search.ref : "";
  return /^[A-Za-z0-9._-]{1,64}$/.test(ref) ? { ref } : {};
}

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/access-denied",
  validateSearch: parseReference,
  component: AccessDeniedPage,
});

function AccessDeniedPage() {
  const { ref } = Route.useSearch();
  const navigate = useNavigate();

  return (
    <AppPageShell>
      <AppCard>
        <h1 className="text-2xl font-medium leading-8">{ACCESS_DENIED_SCREEN.title}</h1>
        <p className="text-slate-80 text-sm leading-6">{ACCESS_DENIED_SCREEN.body}</p>
        {ref ? (
          <p className="text-slate-80 text-sm leading-6">
            {ACCESS_DENIED_SCREEN.referenceLabel}: <span className="font-mono">{ref}</span>
          </p>
        ) : null}
        <div className="flex w-full flex-col gap-3">
          <Button fullWidth onClick={() => void navigate({ to: "/" })}>
            {ACCESS_DENIED_SCREEN.goBack}
          </Button>
          <Button fullWidth variant="secondary" onClick={() => void authProvider.signOut()}>
            {ACCESS_DENIED_SCREEN.signOut}
          </Button>
        </div>
      </AppCard>
    </AppPageShell>
  );
}
