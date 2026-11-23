import { createRoute, redirect, useNavigate } from "@tanstack/react-router";
import { AppCard, AppPageShell } from "../components/app/AppPageShell";
import { SignInButton } from "../components/signin/controls";
import { HOME_SCREEN } from "../content/signinCopy";
import { useCurrentUser } from "../hooks/useCurrentUser";
import { loadMe } from "../lib/me";
import { Route as rootRoute } from "./__root";

const HONORIFIC = /^(dr|mr|mrs|ms|mx|prof)\.?$/i;

// "Dr. Amit Patel" -> "Amit"; "Jane Doe" -> "Jane".
export function firstName(fullName: string | undefined): string {
  const parts = (fullName ?? "").trim().split(/\s+/).filter(Boolean);
  return parts.find((p) => !HONORIFIC.test(p)) ?? "";
}

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/home",
  async beforeLoad() {
    const me = await loadMe();
    if (!me?.linked || !me.customerId) throw redirect({ to: "/" });
    return { customerId: me.customerId, customerName: me.customerName ?? "" };
  },
  component: HomeScreen,
});

// 3.13 Signed In (Onboarding Home).
function HomeScreen() {
  const { customerId, customerName } = Route.useRouteContext();
  const { user } = useCurrentUser();
  const navigate = useNavigate();
  return (
    <AppPageShell>
      <AppCard>
        <h1 className="text-2xl font-medium leading-8">
          {HOME_SCREEN.title(firstName(user?.name))}
        </h1>
        <p className="text-slate-80 text-sm leading-6">{HOME_SCREEN.body(customerName)}</p>
        <SignInButton
          onClick={() => void navigate({ to: "/onboarding/welcome", search: { customerId } })}
        >
          {HOME_SCREEN.continue}
        </SignInButton>
        {/* "Start over from the invitation" arrives with the invitation flows. */}
      </AppCard>
    </AppPageShell>
  );
}
