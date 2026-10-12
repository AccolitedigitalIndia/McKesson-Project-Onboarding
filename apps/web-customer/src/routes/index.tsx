import { createRoute, Link, redirect } from "@tanstack/react-router";
import { WEB_ENV } from "@lasso/api-types";
import { Route as rootRoute } from "./__root";
import { AppShell } from "../components/layout/AppShell";
import { SectionCard, SectionCardHeader } from "../components/common";
import { useCustomers } from "../hooks/onboarding/useCustomers";

// Hero demo customer (Patel Ophthalmology). Swap for an org_id -> customer
// lookup once real tenants are provisioned.
const HERO_CUSTOMER_ID = "cust-patel-ophthalmology";

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  beforeLoad() {
    // Okta sign-in returns here. External customers go straight to their
    // onboarding welcome page; staff use the separate web-internal app (SSO).
    // Mock mode keeps the experience picker for local dev.
    if (WEB_ENV.authProvider === "okta") {
      throw redirect({
        to: "/onboarding/welcome",
        search: { customerId: HERO_CUSTOMER_ID },
      });
    }
  },
  component: LandingPage,
});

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
