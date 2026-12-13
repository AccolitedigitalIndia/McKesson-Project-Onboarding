import type { CustomerProfile } from "@mckesson/api-types";
import type { PipelineCustomer, PipelineStatus } from "./mockPipelineData";

// Pipeline-specific narrative columns (currentStep, status, assignee) don't
// exist on CustomerProfile and aren't currently exposed by any list endpoint.
// Until an enriched endpoint lands, we overlay these per-fixture so the demo
// narrative on /internal/pipeline stays deterministic. Keys match the seeded
// customer ids in apps/mckesson-onboard-bff-customer/src/app/data/customers.json.
//
// TODO(B1.6): once GET /onboarding/{id}/status is live, drop this overlay
// and derive currentStep + status per row from the status response (assignee
// still needs an upstream source — likely a future internal-pipeline endpoint).
interface PipelineOverlay {
  currentStep: string;
  status: PipelineStatus;
  assignee: string;
}

const OVERLAY: Record<string, PipelineOverlay> = {
  "cust-patel-ophthalmology": {
    currentStep: "Configure Requirements",
    status: "active",
    assignee: "Tiffany Ritz",
  },
  "cust-midwest-health-alliance": {
    currentStep: "Submit Documents",
    status: "active",
    assignee: "Marcus Dean",
  },
  "cust-novamed-gpo": {
    currentStep: "In Review",
    status: "pending",
    assignee: "Priya Iyer",
  },
  "cust-riverside-care": {
    currentStep: "Verify Data",
    status: "blocked",
    assignee: "Janet Kowalski",
  },
  "cust-horizon-medical-supply": {
    currentStep: "Ready to Launch",
    status: "complete",
    assignee: "Daniel Nguyen",
  },
};

const DEFAULT_OVERLAY: PipelineOverlay = {
  currentStep: "Verify Data",
  status: "pending",
  assignee: "Unassigned",
};

export function toPipelineCustomer(profile: CustomerProfile): PipelineCustomer {
  const overlay = OVERLAY[profile.id] ?? DEFAULT_OVERLAY;
  return {
    customerId: profile.id,
    name: profile.businessInfo.dba ?? profile.businessInfo.legalName,
    archetype: profile.archetype,
    currentStep: overlay.currentStep,
    status: overlay.status,
    assignee: overlay.assignee,
    lastActivityAt: profile.updatedAt,
  };
}
