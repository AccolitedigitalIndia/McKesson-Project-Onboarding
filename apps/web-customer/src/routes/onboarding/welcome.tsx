import { createRoute, useNavigate } from "@tanstack/react-router";
import { REQUIREMENT_CATEGORY_LABELS, type RequirementsConfigItem } from "@mckesson/api-types";
import { Route as onboardingLayout, useOnboardingNav } from "./__layout";
import { useOnboardingDraft } from "../../store/onboardingDraft";
import { useRequirementsConfig } from "../../hooks/onboarding/useRequirementsConfig";
import { WelcomeHero } from "../../components/onboarding/welcome/WelcomeHero";
import { HowItWorksPanel } from "../../components/onboarding/welcome/HowItWorksPanel";
import { PrepareChecklist } from "../../components/onboarding/welcome/PrepareChecklist";
import type {
  PrepareCategory,
  PrepareDocument,
} from "../../components/onboarding/welcome/PrepareChecklist";
import { ProcessTimeline } from "../../components/onboarding/welcome/ProcessTimeline";
import { SupportSection } from "../../components/onboarding/welcome/SupportSection";
import { PrimaryButton } from "../../components/common";

export const Route = createRoute({
  getParentRoute: () => onboardingLayout,
  path: "/welcome",
  component: WelcomePage,
});

function toPrepareCategories(items: RequirementsConfigItem[]): PrepareCategory[] {
  const map = new Map<string, { id: string; label: string; documents: PrepareDocument[] }>();
  for (const item of items) {
    if (!map.has(item.category)) {
      map.set(item.category, {
        id: item.category,
        label: REQUIREMENT_CATEGORY_LABELS[item.category],
        documents: [],
      });
    }
    map.get(item.category)!.documents.push({
      id: item.id,
      title: item.label,
      description: item.description,
      category: item.category,
    });
  }
  return [...map.values()];
}

const STEP_ROUTES: Record<1 | 2 | 3, string> = {
  1: "/onboarding/step-1",
  2: "/onboarding/step-2",
  3: "/onboarding/step-3",
};

const ROUTE_LABELS: Record<string, string> = {
  "/onboarding/step-1": "Step 1 of 3",
  "/onboarding/step-2": "Step 2 of 3",
  "/onboarding/step-3": "Step 3 of 3",
  "/onboarding/chat": "Chat",
  "/onboarding/upload": "Document Upload",
  "/onboarding/review": "Review & Sign",
  "/onboarding/execution-hub": "Execution Hub",
  "/onboarding/status-updates": "Status Updates",
};

function WelcomePage() {
  const { customer, goContinue, customerId } = useOnboardingNav();
  const { state, dispatch } = useOnboardingDraft();
  const navigate = useNavigate();

  const archetype = customer?.archetype ?? "other";
  const { data: requirements = [] } = useRequirementsConfig(archetype);

  const practiceName = customer?.businessInfo.legalName ?? "your practice";
  const practiceLocation = customer
    ? `${customer.legalAddress.city}, ${customer.legalAddress.state}`
    : undefined;
  const categories = toPrepareCategories(requirements);

  function handleFreshStart() {
    dispatch({ type: "SET_STARTED" });
    goContinue();
  }

  const resumeRoute = state.savedRoute ?? STEP_ROUTES[state.currentStep];
  const resumeLabel = ROUTE_LABELS[resumeRoute] ?? "In Progress";

  function handleResume() {
    navigate({ to: resumeRoute, search: { customerId } });
  }

  return (
    <div className="flex flex-col">
      {state.hasStarted ? (
        <>
          <WelcomeHero
            practiceName={practiceName}
            practiceLocation={practiceLocation}
            hasStarted
            onStart={handleResume}
          />
          <ReturningProgressCard resumeLabel={resumeLabel} onContinue={handleResume} />
        </>
      ) : (
        <>
          <WelcomeHero
            practiceName={practiceName}
            practiceLocation={practiceLocation}
            hasStarted={false}
            onStart={handleFreshStart}
          />
          <HowItWorksPanel />
          <PrepareChecklist categories={categories} />
          <SupportSection />
          <ProcessTimeline />
        </>
      )}
    </div>
  );
}

interface ReturningProgressCardProps {
  resumeLabel: string;
  onContinue: () => void;
}

function ReturningProgressCard({ resumeLabel, onContinue }: ReturningProgressCardProps) {
  return (
    <section className="px-[136px] py-[80px]">
      <div className="bg-sidebar-gradient border-border-light rounded-card flex items-center justify-between border px-10 py-8">
        <div className="flex flex-col gap-2">
          <p className="text-sidebar-text text-xl font-semibold">Pick up where you left off</p>
          <p className="text-sidebar-muted text-sm">{resumeLabel} — In Progress</p>
        </div>
        <PrimaryButton
          onClick={onContinue}
          className="text-slate hover:bg-cta-warm-hover bg-cta-warm focus-visible:ring-slate shrink-0"
        >
          Continue Onboarding
        </PrimaryButton>
      </div>
    </section>
  );
}
