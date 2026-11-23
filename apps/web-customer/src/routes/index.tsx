import { createRoute, Link, redirect } from "@tanstack/react-router";
import { loadMe } from "../lib/me";
import { Route as rootRoute } from "./__root";
import { AppShell } from "../components/layout/AppShell";
import { AppCard, AppPageShell } from "../components/app/AppPageShell";
import { Spinner } from "../components/app/Spinner";
import { ROUTING_SCREEN } from "../content/signinCopy";
import { SectionCard, SectionCardHeader } from "../components/common";
import { useCustomers } from "../hooks/onboarding/useCustomers";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  async beforeLoad() {
    // Login returns here. Send each user to the customer their account is
    // linked to (GET /me). Staff without a link keep the experience picker;
    // anyone else has no access. loadMe() is null only in mock-auth local dev
    // without a customer directory, which keeps the picker too.
    const me = await loadMe();
    if (!me) return;
    if (me.linked && me.customerId) throw redirect({ to: "/home" });
    if (!me.isInternal) throw redirect({ to: "/no-access" });
  },
  // 0.5 Post-Sign-In Routing, shown while /me decides where the user goes.
  pendingMs: 0,
  pendingMinMs: 400,
  pendingComponent: RoutingScreen,
  component: LandingPage,
});

function RoutingScreen() {
  return (
    <AppPageShell>
      <AppCard>
        <Spinner />
        <h1 className="text-2xl font-medium leading-8">{ROUTING_SCREEN.title}</h1>
        <p role="status" className="text-slate-80 text-sm leading-6">
          {ROUTING_SCREEN.body}
        </p>
      </AppCard>
    </AppPageShell>
  );
}

function LandingPage() {
  const { data: customers, isLoading, isError, error, refetch } = useCustomers();

  return (
    <AppShell>
      <div className="mx-auto flex max-w-3xl flex-col gap-8 py-8">
        <header className="flex flex-col gap-1">
          <p className="text-text-secondary text-[10px] font-normal uppercase tracking-[1.4px]">
            Demo
          </p>
          <h1 className="text-text-primary text-2xl font-semibold leading-tight">
            Choose an experience
          </h1>
          <p className="text-text-secondary text-sm">
            Jump into the McKesson employee experience or any seeded customer's onboarding flow.
          </p>
        </header>

        <SectionCard>
          <SectionCardHeader title="McKesson" />
          <ul className="divide-border divide-y">
            <LandingLink to="/internal/dashboard" label="McKesson Onboard experience" />
          </ul>
        </SectionCard>

        <SectionCard>
          <SectionCardHeader title="Customers" />
          {isLoading && <p className="text-text-secondary px-6 py-4 text-sm">Loading customers…</p>}
          {isError && (
            <p className="text-error px-6 py-4 text-sm">
              Failed to load customers. {error?.message}{" "}
              <button onClick={() => void refetch()} className="underline">
                Retry
              </button>
            </p>
          )}
          {customers && (
            <ul className="divide-border divide-y">
              {customers.map((c) => (
                <CustomerLandingLink
                  key={c.id}
                  customerId={c.id}
                  label={`${c.businessInfo.legalName} experience`}
                />
              ))}
            </ul>
          )}
        </SectionCard>
      </div>
    </AppShell>
  );
}

interface LandingLinkProps {
  to: "/internal/dashboard";
  label: string;
}

function LandingLink({ to, label }: LandingLinkProps) {
  return (
    <li>
      <Link
        to={to}
        className="text-primary hover:bg-surface-header flex items-center justify-between px-6 py-4 text-sm font-medium transition-colors duration-150"
      >
        <span>{label}</span>
        <span aria-hidden="true">→</span>
      </Link>
    </li>
  );
}

interface CustomerLandingLinkProps {
  customerId: string;
  label: string;
}

function CustomerLandingLink({ customerId, label }: CustomerLandingLinkProps) {
  return (
    <li>
      <Link
        to="/onboarding/welcome"
        search={{ customerId }}
        className="text-primary hover:bg-surface-header flex items-center justify-between px-6 py-4 text-sm font-medium transition-colors duration-150"
      >
        <span>{label}</span>
        <span aria-hidden="true">→</span>
      </Link>
    </li>
  );
}
