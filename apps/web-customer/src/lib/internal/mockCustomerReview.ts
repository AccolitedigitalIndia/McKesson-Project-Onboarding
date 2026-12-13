import type {
  AIInsightItem,
  Archetype,
  OnboardingStatus,
  RegulatoryVerificationRecord,
  RiskProfile,
} from "@mckesson/api-types";

// Types + label maps for the M1.4 customer detail / review view, plus the
// portions of the data shape that have NO API source yet (documents,
// internal review notes, onboarding-progress overlay). Real fields —
// customer profile, verifications, insights — come from I1.2 hooks at
// the route layer; toCustomerReviewData() assembles those with the
// extras returned here.
//
// TODO(B1.3): drop `documents` from extras once a documents-list endpoint
// lands. Today there's no GET /documents/by-customer/{id}.
// TODO(B1): drop `internal` from extras once a risk-scoring service ships;
// today these are demo-fabricated.
// TODO(B1): drop `onboarding` overlay once a "GET onboarding state by
// customer id" endpoint exists. The current /onboarding/{id}/status route
// is keyed by submission_id (post-submit) and doesn't cover the pre-submit
// wizard state the review view needs.

export interface SubmittedDocument {
  id: string;
  name: string;
  uploadedAt: string;
  status: "received" | "processing" | "approved" | "rejected";
}

export interface InternalReviewNotes {
  riskProfile: RiskProfile;
  /** 0–100. Demo-fabricated; real score will come from B1's scoring service. */
  riskScore: number;
  complianceNotes: string[];
}

export interface OnboardingProgressOverlay {
  status: OnboardingStatus;
  currentStep: string;
  completedSteps: string[];
  confidenceScore: number | null;
  updatedAt: string;
}

export interface CustomerExtras {
  onboarding: OnboardingProgressOverlay;
  documents: SubmittedDocument[];
  internal: InternalReviewNotes;
}

// CustomerReviewData remains the prop shape consumed by
// components/internal/CustomerReview.tsx. It mirrors a subset of the
// shared-ts response types so the route-level adapter can swap mock for
// real data field-by-field.
export interface CustomerReviewData {
  customer: {
    id: string;
    legalName: string;
    dba: string | null;
    archetype: Archetype;
    primaryContact: {
      name: string;
      title: string;
      email: string;
      phone: string;
    };
    legalAddress: {
      line1: string;
      city: string;
      state: string;
      zip: string;
    };
    estimatedAnnualPurchaseUsd: number | null;
  };
  onboarding: OnboardingProgressOverlay;
  verifications: RegulatoryVerificationRecord[];
  documents: SubmittedDocument[];
  insights: AIInsightItem[];
  internal: InternalReviewNotes;
}

const MOCK_EXTRAS: Record<string, CustomerExtras> = {
  "cust-patel-ophthalmology": {
    onboarding: {
      status: "draft",
      currentStep: "Configure Requirements",
      completedSteps: ["Business Info", "Submit Documents"],
      confidenceScore: 0.87,
      updatedAt: "2026-04-16T14:30:00Z",
    },
    documents: [
      {
        id: "doc-patel-w9",
        name: "W-9 Tax Form.pdf",
        uploadedAt: "2026-04-09T12:00:00Z",
        status: "approved",
      },
      {
        id: "doc-patel-license",
        name: "State License Certificate.pdf",
        uploadedAt: "2026-04-10T09:00:00Z",
        status: "approved",
      },
    ],
    internal: {
      riskProfile: "low",
      riskScore: 18,
      complianceNotes: [
        "Ophthalmology specialty — controlled substance volume expected to be low.",
        "State license expiring 2027-06-30; renewal reminder on file.",
      ],
    },
  },

  "cust-midwest-health-alliance": {
    onboarding: {
      status: "draft",
      currentStep: "Submit Documents",
      completedSteps: ["Business Info"],
      confidenceScore: 0.74,
      updatedAt: "2026-04-05T11:30:00Z",
    },
    documents: [
      {
        id: "doc-midwest-w9",
        name: "W-9 Tax Form.pdf",
        uploadedAt: "2026-04-03T10:00:00Z",
        status: "approved",
      },
      {
        id: "doc-midwest-accreditation",
        name: "Joint Commission Accreditation.pdf",
        uploadedAt: "2026-04-04T07:55:00Z",
        status: "processing",
      },
    ],
    internal: {
      riskProfile: "medium",
      riskScore: 42,
      complianceNotes: [
        "Large-volume account. Requires quarterly compliance review.",
        "Watch accreditation renewal — flagged by AI (expires 2026-06-08).",
      ],
    },
  },

  "cust-novamed-gpo": {
    onboarding: {
      status: "in_review",
      currentStep: "In Review",
      completedSteps: ["Business Info", "Submit Documents", "Configure Requirements"],
      confidenceScore: 0.79,
      updatedAt: "2026-04-01T09:10:00Z",
    },
    documents: [
      {
        id: "doc-novamed-w9",
        name: "W-9 Tax Form.pdf",
        uploadedAt: "2026-03-29T14:00:00Z",
        status: "approved",
      },
      {
        id: "doc-novamed-member-list",
        name: "Member Facility List.xlsx",
        uploadedAt: "2026-03-30T09:30:00Z",
        status: "received",
      },
    ],
    internal: {
      riskProfile: "medium",
      riskScore: 35,
      complianceNotes: [
        "Awaiting D&B credit report before final approval.",
        "Contract structure requires legal sign-off — ticket #LGL-2114 opened.",
      ],
    },
  },

  "cust-riverside-care": {
    onboarding: {
      status: "draft",
      currentStep: "Verify Data",
      completedSteps: ["Business Info", "Submit Documents"],
      confidenceScore: 0.52,
      updatedAt: "2026-03-28T10:05:00Z",
    },
    documents: [
      {
        id: "doc-riverside-w9",
        name: "W-9 Tax Form.pdf",
        uploadedAt: "2026-03-26T08:00:00Z",
        status: "approved",
      },
      {
        id: "doc-riverside-license",
        name: "State License (Ohio).pdf",
        uploadedAt: "2026-03-26T08:02:00Z",
        status: "rejected",
      },
    ],
    internal: {
      riskProfile: "high",
      riskScore: 78,
      complianceNotes: [
        "BLOCKED: license probation requires compliance team sign-off.",
        "Compliance ticket #CMP-3309 open; Owen Reyes assigned.",
      ],
    },
  },

  "cust-horizon-medical-supply": {
    onboarding: {
      status: "approved",
      currentStep: "Ready to Launch",
      completedSteps: ["Business Info", "Submit Documents", "Configure Requirements", "In Review"],
      confidenceScore: 0.95,
      updatedAt: "2026-04-08T12:05:00Z",
    },
    documents: [
      {
        id: "doc-horizon-w9",
        name: "W-9 Tax Form.pdf",
        uploadedAt: "2026-04-05T10:00:00Z",
        status: "approved",
      },
      {
        id: "doc-horizon-license",
        name: "TX DSHS Distributor License.pdf",
        uploadedAt: "2026-04-05T10:02:00Z",
        status: "approved",
      },
      {
        id: "doc-horizon-credit",
        name: "D&B Credit Report.pdf",
        uploadedAt: "2026-04-07T09:35:00Z",
        status: "approved",
      },
    ],
    internal: {
      riskProfile: "low",
      riskScore: 12,
      complianceNotes: ["Clean onboarding. Ready for launch pending final contract signature."],
    },
  },
};

// Default for any customer id the seed doesn't cover (e.g. a future fixture
// added on the API side before extras here). Keeps the page from blowing up
// while the overlay catches up.
function defaultExtras(fallbackUpdatedAt: string): CustomerExtras {
  return {
    onboarding: {
      status: "draft",
      currentStep: "Verify Data",
      completedSteps: [],
      confidenceScore: null,
      updatedAt: fallbackUpdatedAt,
    },
    documents: [],
    internal: {
      riskProfile: "medium",
      riskScore: 50,
      complianceNotes: [],
    },
  };
}

export function getMockCustomerExtras(
  customerId: string,
  fallbackUpdatedAt: string,
): CustomerExtras {
  return MOCK_EXTRAS[customerId] ?? defaultExtras(fallbackUpdatedAt);
}

export const ONBOARDING_STATUS_LABELS: Record<OnboardingStatus, string> = {
  draft: "Draft",
  in_review: "In Review",
  submitted: "Submitted",
  approved: "Approved",
  rejected: "Rejected",
};

export const VERIFICATION_TYPE_LABELS: Record<RegulatoryVerificationRecord["type"], string> = {
  dea: "DEA Registration",
  npi: "NPI",
  state_license: "State License",
  accreditation: "Accreditation",
  credit: "Credit Report",
  gln: "GLN",
  hin: "HIN",
};

export const RISK_PROFILE_LABELS: Record<RiskProfile, string> = {
  low: "Low",
  medium: "Medium",
  high: "High",
};

export const DOCUMENT_STATUS_LABELS: Record<SubmittedDocument["status"], string> = {
  received: "Received",
  processing: "Processing",
  approved: "Approved",
  rejected: "Rejected",
};
