import { createRoute, useNavigate } from "@tanstack/react-router";
import { Route as onboardingLayout, useOnboardingNav } from "./__layout";
import { useValidationQuery, useSaveDraftMutation } from "../../hooks/useOnboardingQueries";
import type { RegulatoryVerificationRecord } from "@mckesson/api-types";
import { Banner, PrimaryButton, SecondaryButton } from "../../components/common";
import { WizardProgressBar } from "../../components/common/form/WizardProgressBar";
import { StepHeader, type ConfidenceLevel } from "../../components/onboarding/step1/StepHeader";
import { BusinessInfoSection } from "../../components/onboarding/step1/BusinessInfoSection";
import { RegulatoryVerificationSection } from "../../components/onboarding/step1/RegulatoryVerificationSection";

export const Route = createRoute({
  getParentRoute: () => onboardingLayout,
  path: "/step-1",
  component: Step1Page,
});

// TODO: replace threshold mapping with a backend-supplied level enum
// (e.g. confidence: { score, level }) so label logic lives in one place.
function confidenceLabel(score: number | null | undefined): string | undefined {
  if (score == null) return undefined;
  if (score >= 0.9) return "VOC Secured";
  if (score >= 0.7) return "Review Needed";
  return "Action Required";
}

function deriveConfidenceLevel(records: RegulatoryVerificationRecord[]): ConfidenceLevel {
  if (records.length === 0) return null;
  if (records.some((r) => r.status === "failed")) return "low";
  if (records.some((r) => r.status === "warning")) return "medium";
  return "high";
}

function Step1Page() {
  const { customer, customerId } = useOnboardingNav();
  const navigate = useNavigate();
  const saveDraftMutation = useSaveDraftMutation();

  const {
    data: validationData,
    isLoading: validationLoading,
    isError: validationError,
  } = useValidationQuery(customerId);

  async function handleContinue() {
    try {
      await saveDraftMutation.mutateAsync({ customerId, step: "verify", data: {} });
    } catch {
      // step-1 is read-only — no user input to persist; navigate regardless
    }
    navigate({ to: "/onboarding/step-2", search: { customerId } });
  }

  const validationRecords = validationData?.records ?? [];
  const score = validationData?.confidenceScore;
  const confidenceLevel = deriveConfidenceLevel(validationRecords);

  return (
    <div className="flex flex-col">
      <StepHeader
        title="Verify Information"
        subtitle="Review and confirm automatically verified information before continuing."
        confidenceScore={score}
        confidenceLabel={confidenceLabel(score)}
        confidenceLevel={validationLoading ? null : confidenceLevel}
        isLoading={validationLoading}
        isError={validationError}
      />

      <div className="flex flex-col gap-6 px-6 py-10 lg:px-[100px]">
        <WizardProgressBar
          currentStep={1}
          percentComplete={Math.round((1 / 8) * 100)}
          customerName={customer?.businessInfo.legalName}
        />

        {validationError && (
          <Banner
            variant="warning"
            title="Verification data unavailable"
            message="Regulatory verification could not be loaded. Cached data is shown where available."
          />
        )}

        {customer ? (
          <BusinessInfoSection customer={customer} />
        ) : (
          <div className="bg-surface border-border rounded-card flex items-center justify-center border p-10">
            <p className="text-text-secondary text-sm">Customer information could not be loaded.</p>
          </div>
        )}

        <RegulatoryVerificationSection
          records={validationRecords}
          isLoading={validationLoading}
          isError={validationError}
        />

        <div className="flex justify-between pt-4">
          <SecondaryButton
            onClick={() => navigate({ to: "/internal/pipeline" })}
            className="bg-white"
          >
            Back
          </SecondaryButton>
          <PrimaryButton onClick={handleContinue} disabled={saveDraftMutation.isPending}>
            Continue
          </PrimaryButton>
        </div>
      </div>
    </div>
  );
}
