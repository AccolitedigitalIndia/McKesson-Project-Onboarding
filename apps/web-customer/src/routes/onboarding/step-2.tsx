import { useEffect } from "react";
import { createRoute, useNavigate } from "@tanstack/react-router";
import type { Archetype } from "@mckesson/api-types";
import { Route as onboardingLayout, useOnboardingNav } from "./__layout";
import { Banner, PrimaryButton, SecondaryButton } from "../../components/common";
import { ErrorFallback } from "../../components/common/ErrorFallback";
import { RequirementsSection } from "../../components/onboarding/RequirementsSection";
import { useRequirementsConfigQuery, useSaveDraftMutation } from "../../hooks/useOnboardingQueries";
import { useOnboardingDraft } from "../../store/onboardingDraft";

import { getSaveDraftErrorMessage } from "../../utils/errorMessages";

export const Route = createRoute({
  getParentRoute: () => onboardingLayout,
  path: "/step-2",
  component: Step2Page,
});

const CATEGORY_ORDER = ["financial_documentation", "regulatory_verification"] as const;

const CATEGORY_LABELS: Record<string, string> = {
  financial_documentation: "Financial Documentation",
  regulatory_verification: "Regulatory Verification",
};

function Step2Page() {
  const { customer, customerId, goBack } = useOnboardingNav();
  const navigate = useNavigate();
  const archetype: Archetype = customer?.archetype ?? "other";

  const {
    data: requirements,
    isLoading,
    isError,
    error,
    refetch,
  } = useRequirementsConfigQuery(archetype);
  const { state, dispatch } = useOnboardingDraft();
  const saveDraftMutation = useSaveDraftMutation();

  useEffect(() => {
    dispatch({ type: "RESET" });
  }, [customerId, dispatch]);

  function handleToggle(id: string, checked: boolean) {
    dispatch({ type: "TOGGLE_REQUIREMENT", payload: { id, checked } });
  }

  async function handleContinue() {
    try {
      await saveDraftMutation.mutateAsync({
        customerId,
        step: "documents",
        data: state.pendingToggles,
      });
    } catch {
      // Banner shown via saveDraftMutation.isError — block navigation so
      // pendingToggles are not silently lost on submit.
      return;
    }
    navigate({ to: "/onboarding/step-3", search: { customerId } });
  }

  // Requirements config is a blocking fetch — the page cannot render meaningful
  // content without the requirements list.
  if (isError) {
    return (
      <div className="mx-auto max-w-4xl py-8">
        <ErrorFallback error={error} onRetry={() => void refetch()} />
      </div>
    );
  }

  const sections = CATEGORY_ORDER.map((cat) => {
    const items = (requirements ?? []).filter((item) => item.category === cat);
    const helperLabel =
      cat === "financial_documentation"
        ? (items[0]?.scopeNote ?? undefined)
        : "Regulatory requirements";
    return { cat, items, helperLabel };
  }).filter((s) => s.items.length > 0);

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6 py-8">
      <div className="bg-sidebar-gradient rounded-card px-8 py-6">
        <p className="text-sidebar-muted mb-1 text-xs font-normal uppercase tracking-[0.12em]">
          Step 2 of 3
        </p>
        <h1 className="text-surface text-xl font-semibold">Configure Requirements</h1>
        <p className="text-sidebar-muted mt-1 text-sm">
          Select the documentation and agreements required for this customer.
        </p>
      </div>

      {isLoading && (
        <div className="bg-surface rounded-card border-border flex min-h-48 items-center justify-center border px-8 py-10">
          <span className="text-text-secondary text-sm">Loading requirements…</span>
        </div>
      )}

      {/* Save-draft failure — navigation is blocked until save succeeds */}
      <div aria-live="polite">
        {saveDraftMutation.isError && (
          <Banner
            variant="warning"
            title="Changes not saved"
            message={getSaveDraftErrorMessage(saveDraftMutation.error)}
          />
        )}
      </div>

      {!isLoading &&
        sections.map(({ cat, items, helperLabel }) => (
          <RequirementsSection
            key={cat}
            title={CATEGORY_LABELS[cat] ?? cat}
            helperLabel={helperLabel}
            items={items}
            pendingToggles={state.pendingToggles}
            onToggle={handleToggle}
          />
        ))}

      <div className="flex justify-between">
        <SecondaryButton onClick={goBack}>Back</SecondaryButton>
        <PrimaryButton onClick={handleContinue} disabled={isLoading || saveDraftMutation.isPending}>
          Continue
        </PrimaryButton>
      </div>
    </div>
  );
}
