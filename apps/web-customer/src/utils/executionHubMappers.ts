import type { ActivationStage, ActivationStageItem, CustomerProfile } from "@mckesson/api-types";
import type { ActionItemRowProps } from "../components/onboarding/execution-hub/ActionItemRow";
import type { SummarySection } from "../components/onboarding/execution-hub/CompletionSummary";

export function derivePageStage(currentStage: ActivationStage): "in-review" | "activating" {
  return currentStage === "account_provisioning" || currentStage === "activated"
    ? "activating"
    : "in-review";
}

export function mapStagesToMilestones(stages: ActivationStageItem[]) {
  return stages.map((s) => ({
    id: s.id,
    label: s.label,
    status:
      s.status === "complete"
        ? ("complete" as const)
        : s.status === "in_progress"
          ? ("in-progress" as const)
          : ("pending" as const),
  }));
}

// Only failed or blocked stages surface as action items.
// API "failed" → ActionItemRow "blocked" (both show "Contact Support" CTA).
export function mapStagesToActionItems(stages: ActivationStageItem[]): ActionItemRowProps[] {
  return stages
    .filter((s) => s.status === "failed" || s.status === "blocked")
    .map((s) => ({
      id: s.id,
      label: s.label,
      description: s.failureReason ?? undefined,
      status: "blocked" as const,
    }));
}

// Terminal = activated OR any stage permanently failed. "blocked" is a
// compliance hold that an internal reviewer can resolve, so polling continues.
export function isTerminalStage(
  currentStage: ActivationStage,
  stages: ActivationStageItem[],
): boolean {
  if (currentStage === "activated") return true;
  return stages.some((s) => s.status === "failed");
}

export function buildCompletionSummary(customer: CustomerProfile): SummarySection[] {
  const { businessInfo, legalAddress, contacts } = customer;
  const primary = contacts.find((c) => c.role === "primary");

  const practiceFields = [
    { label: "Legal Name", value: businessInfo.legalName },
    ...(businessInfo.dba ? [{ label: "DBA", value: businessInfo.dba }] : []),
    ...(businessInfo.specialty ? [{ label: "Specialty", value: businessInfo.specialty }] : []),
    { label: "Tax ID", value: businessInfo.taxId },
    ...(businessInfo.npi ? [{ label: "NPI", value: businessInfo.npi }] : []),
    ...(businessInfo.dea ? [{ label: "DEA", value: businessInfo.dea }] : []),
  ];

  const addressFields = [
    { label: "Street", value: legalAddress.line1 },
    ...(legalAddress.line2 ? [{ label: "", value: legalAddress.line2 }] : []),
    {
      label: "City / State / Zip",
      value: `${legalAddress.city}, ${legalAddress.state} ${legalAddress.zip}`,
    },
  ];

  const contactFields = primary
    ? [
        { label: "Name", value: `${primary.firstName} ${primary.lastName}` },
        ...(primary.title ? [{ label: "Title", value: primary.title }] : []),
        ...(primary.email ? [{ label: "Email", value: primary.email }] : []),
        ...(primary.phone ? [{ label: "Phone", value: primary.phone }] : []),
      ]
    : [];

  const sections: SummarySection[] = [
    { id: "practice", title: "Practice Information", fields: practiceFields },
    { id: "address", title: "Address", fields: addressFields },
  ];

  if (contactFields.length > 0) {
    sections.push({ id: "contact", title: "Primary Contact", fields: contactFields });
  }

  return sections;
}
