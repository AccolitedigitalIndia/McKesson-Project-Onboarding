import type { Archetype } from "@mckesson/api-types";

// Pipeline status is the internal/operational view ("is this customer moving,
// paused, blocked, or done?") — distinct from OnboardingStatusEnum, which is
// the on-disk onboarding workflow state. Until an enriched list endpoint
// exposes these fields, currentStep/status/assignee are sourced from
// pipelineOverlay.ts and merged with live CustomerProfile data via
// toPipelineCustomer().
export const PIPELINE_STATUSES = ["active", "pending", "blocked", "complete"] as const;
export type PipelineStatus = (typeof PIPELINE_STATUSES)[number];

export interface PipelineCustomer {
  customerId: string;
  name: string;
  archetype: Archetype;
  currentStep: string;
  status: PipelineStatus;
  assignee: string;
  /** ISO-8601 instant; the page formats for display so the data stays sortable. */
  lastActivityAt: string;
}

export const ARCHETYPE_LABELS: Record<Archetype, string> = {
  healthcare_network: "Healthcare Network",
  gpo: "Group Purchasing Organization",
  independent_pharmacy: "Independent Pharmacy",
  ltc_facility: "LTC Facility",
  other: "Other",
};

export const STATUS_LABELS: Record<PipelineStatus, string> = {
  active: "Active",
  pending: "Pending",
  blocked: "Blocked",
  complete: "Complete",
};
