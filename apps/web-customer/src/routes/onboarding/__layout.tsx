import { createRoute, Outlet, redirect, useNavigate, useRouterState } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import { Route as rootRoute } from "../__root";
import { loadMe } from "../../lib/me";
import { AppShell } from "../../components/layout/AppShell";
import { Sidebar } from "../../components/layout/Sidebar";
import { ErrorFallback } from "../../components/common/ErrorFallback";
import { AIInsightCard } from "../../components/onboarding/AIInsightCard";
import { fetchCustomer, fetchInsights } from "../../services/onboardingApi";
import { OnboardingDraftProvider, useOnboardingDraft } from "../../store/onboardingDraft";
import type { AIInsightItem, CustomerProfile } from "@mckesson/api-types";

const STEP_ORDER = [
  "/onboarding/welcome",
  "/onboarding/chat",
  "/onboarding/step-1",
  "/onboarding/step-2",
  "/onboarding/step-3",
  "/onboarding/upload",
  "/onboarding/review",
  "/onboarding/execution-hub",
  "/onboarding/status-updates",
] as const;

const FULL_BLEED_ROUTES = ["/onboarding/chat", "/onboarding/upload", "/onboarding/review"] as const;

type OnboardingNavCtx = {
  customer: CustomerProfile | undefined;
  isLoading: boolean;
  customerId: string;
  goBack: () => void;
  goContinue: () => void;
  saveAndExit: () => void;
};

const OnboardingNavContext = createContext<OnboardingNavCtx | null>(null);

export function useOnboardingNav() {
  const ctx = useContext(OnboardingNavContext);
  if (!ctx) throw new Error("useOnboardingNav must be used within OnboardingLayout");
  return ctx;
}

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: "/onboarding",
  validateSearch: (search: Record<string, unknown>) => ({
    customerId:
      typeof search.customerId === "string" ? search.customerId : "cust-patel-ophthalmology",
  }),
  async beforeLoad({ location, search }) {
    // The customer comes from the account link, not the URL: external users
    // are pinned to their own customerId (the API enforces this too). The
    // default above only matters on the local dev server without a customer
    // directory, where loadMe() is null.
    const me = await loadMe();
    if (!me || me.isInternal) return;
    if (!me.linked || !me.customerId) throw redirect({ to: "/no-access" });
    if (search.customerId !== me.customerId) {
      const params = new URLSearchParams(
        Object.entries({ ...location.search, customerId: me.customerId }).map(([k, v]) => [
          k,
          String(v),
        ]),
      );
      throw redirect({ href: `${location.pathname}?${params.toString()}` });
    }
  },
  component: OnboardingLayout,
});

function deriveStep(pathname: string): 1 | 2 | 3 | undefined {
  if (pathname.includes("step-1")) return 1;
  if (pathname.includes("step-2")) return 2;
  if (pathname.includes("step-3")) return 3;
  return undefined;
}

// Outer shell: owns the queries, then hands off to the inner component which
// sits inside OnboardingDraftProvider and can access the draft context.
function OnboardingLayout() {
  const { customerId } = Route.useSearch();

  const {
    data: customer,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ["customer", customerId],
    queryFn: () => fetchCustomer(customerId),
  });

  const { data: insights } = useQuery({
    queryKey: ["insights", customerId],
    queryFn: () => fetchInsights(customerId),
    enabled: !!customerId,
  });

  return (
    <OnboardingDraftProvider>
      <OnboardingLayoutInner
        customerId={customerId}
        customer={customer}
        isLoading={isLoading}
        isError={isError}
        error={error}
        refetch={refetch}
        insights={insights}
      />
    </OnboardingDraftProvider>
  );
}

interface InnerProps {
  customerId: string;
  customer: CustomerProfile | undefined;
  isLoading: boolean;
  isError: boolean;
  error: Error | null;
  refetch: () => void;
  insights: AIInsightItem[] | undefined;
}

// Inner component: inside OnboardingDraftProvider, so it can dispatch draft actions.
function OnboardingLayoutInner({
  customerId,
  customer,
  isLoading,
  isError,
  error,
  refetch,
  insights,
}: InnerProps) {
  const navigate = useNavigate();
  const { location } = useRouterState();
  const { dispatch } = useOnboardingDraft();

  const currentStep = deriveStep(location.pathname);
  const commInsight = insights?.[0];

  function goBack() {
    const idx = STEP_ORDER.findIndex((p) => location.pathname.startsWith(p));
    if (idx > 0) navigate({ to: STEP_ORDER[idx - 1], search: { customerId } });
  }

  function goContinue() {
    const idx = STEP_ORDER.findIndex((p) => location.pathname.startsWith(p));
    if (idx !== -1 && idx < STEP_ORDER.length - 1)
      navigate({ to: STEP_ORDER[idx + 1], search: { customerId } });
  }

  function saveAndExit() {
    dispatch({
      type: "SAVE_PROGRESS",
      payload: { route: location.pathname, step: currentStep },
    });
    navigate({ to: "/onboarding/welcome", search: { customerId } });
  }

  if (isLoading) {
    return (
      <AppShell>
        <div className="flex min-h-[calc(100vh-4rem)] items-center justify-center">
          <span className="text-text-secondary text-sm">Loading customer data…</span>
        </div>
      </AppShell>
    );
  }

  if (isError) {
    return (
      <AppShell>
        <div className="mx-auto max-w-2xl py-12">
          <ErrorFallback
            error={error ?? new Error("Unknown error")}
            onRetry={() => void refetch()}
          />
        </div>
      </AppShell>
    );
  }

  const isWizardStep = !!currentStep;
  const isFullBleed = FULL_BLEED_ROUTES.some((p) => location.pathname.startsWith(p));

  if (isFullBleed) {
    return (
      <OnboardingNavContext.Provider
        value={{ customer, isLoading, customerId, goBack, goContinue, saveAndExit }}
      >
        <Outlet />
      </OnboardingNavContext.Provider>
    );
  }

  return (
    <OnboardingNavContext.Provider
      value={{ customer, isLoading, customerId, goBack, goContinue, saveAndExit }}
    >
      <AppShell
        sidebar={
          isWizardStep ? (
            <Sidebar
              currentStep={currentStep}
              practiceName={customer?.businessInfo.legalName}
              phaseLabel={`Step ${currentStep} of 3`}
              onBack={goBack}
            >
              {commInsight && (
                <AIInsightCard
                  customerName={customer?.businessInfo.legalName ?? ""}
                  insightItems={commInsight.summaryBullets}
                  sourceText={commInsight.source}
                  badge="Mack AI Insight"
                />
              )}
            </Sidebar>
          ) : undefined
        }
      >
        <Outlet />
      </AppShell>
    </OnboardingNavContext.Provider>
  );
}
