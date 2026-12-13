import { useState } from "react";
import type {
  AIInsightItem,
  InternalActionType,
  OnboardingStatus,
  RegulatoryVerificationRecord,
  StatusVariant,
  VerificationStatus,
} from "@mckesson/api-types";
import { SectionCard, SectionCardHeader, DetailRow, SecondaryButton } from "../common";
import { usePostAction } from "../../hooks/onboarding";
import { ActionsPanel } from "./ActionsPanel";
import { ActionNoteModal } from "./ActionNoteModal";
import { ARCHETYPE_LABELS } from "../../lib/internal/mockPipelineData";
import {
  DOCUMENT_STATUS_LABELS,
  ONBOARDING_STATUS_LABELS,
  RISK_PROFILE_LABELS,
  VERIFICATION_TYPE_LABELS,
  type CustomerReviewData,
  type SubmittedDocument,
} from "../../lib/internal/mockCustomerReview";

// M1.4 customer detail / review view. Read-only mirror of what the customer
// sees in their Step 1 + Step 2 flow, plus internal-only fields (risk score,
// compliance notes, raw verification sources).
//
// Hydration: the route layer (routes/internal/customer/$customerId.tsx)
// composes useCustomer + useValidation + useInsights and passes the
// adapted CustomerReviewData here. Documents and internal review notes
// still come from local mocks until their backend endpoints land —
// see TODOs in mockCustomerReview.ts.
//
// M1.5: ActionsPanel docks beneath the customer overview, and warning rows
// in the verifications section expose a per-row Override button.

interface CustomerReviewProps {
  data: CustomerReviewData;
  /**
   * Active onboarding submission to action against. Required by M1.5 for
   * the Approve / Request Info / Place Hold / Override flows. The route
   * resolves this from the post-submit submission record.
   */
  submissionId: string | null;
}

export function CustomerReview({ data, submissionId }: CustomerReviewProps) {
  const { customer, onboarding, verifications, documents, insights, internal } = data;
  const isTerminal = onboarding.status === "approved" || onboarding.status === "rejected";

  const [overrideTarget, setOverrideTarget] = useState<string | null>(null);
  const overrideMutation = usePostAction();

  return (
    <div className="flex flex-col gap-6">
      <CustomerOverviewSection data={data} />
      <ActionsPanel submissionId={submissionId} onboardingStatus={onboarding.status} />
      <OnboardingProgressSection
        status={onboarding.status}
        currentStep={onboarding.currentStep}
        completedSteps={onboarding.completedSteps}
        confidenceScore={onboarding.confidenceScore}
        updatedAt={onboarding.updatedAt}
      />
      <VerificationSection
        verifications={verifications}
        canOverride={!isTerminal && submissionId !== null}
        onOverride={setOverrideTarget}
      />
      <DocumentsSection documents={documents} />
      <InsightsSection insights={insights} />
      <InternalNotesSection internal={internal} customerName={customer.dba ?? customer.legalName} />

      {submissionId !== null && (
        <ActionNoteModal
          isOpen={overrideTarget !== null}
          onClose={() => setOverrideTarget(null)}
          actionType={"override_warning" satisfies InternalActionType}
          submissionId={submissionId}
          verificationId={overrideTarget ?? undefined}
          mutation={overrideMutation}
        />
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Customer overview
// ---------------------------------------------------------------------------

function CustomerOverviewSection({ data }: { data: CustomerReviewData }) {
  const { customer } = data;
  const addressValue = `${customer.legalAddress.line1}, ${customer.legalAddress.city}, ${customer.legalAddress.state} ${customer.legalAddress.zip}`;
  return (
    <SectionCard>
      <SectionCardHeader title="Customer Overview" helperLabel="Step 1" />
      <div className="divide-border divide-y px-6">
        <DetailRow label="Legal name" value={customer.legalName} />
        {customer.dba && customer.dba !== customer.legalName && (
          <DetailRow label="DBA" value={customer.dba} />
        )}
        <DetailRow label="Archetype" value={ARCHETYPE_LABELS[customer.archetype]} />
        <DetailRow label="Primary contact" value={customer.primaryContact.name} />
        <DetailRow label="Contact title" value={customer.primaryContact.title} />
        <DetailRow label="Email" value={customer.primaryContact.email} />
        <DetailRow label="Phone" value={customer.primaryContact.phone} />
        <DetailRow label="Legal address" value={addressValue} />
        <DetailRow
          label="Estimated annual purchase"
          value={formatCurrency(customer.estimatedAnnualPurchaseUsd)}
        />
      </div>
    </SectionCard>
  );
}

// ---------------------------------------------------------------------------
// Onboarding progress
// ---------------------------------------------------------------------------

interface OnboardingProgressProps {
  status: OnboardingStatus;
  currentStep: string;
  completedSteps: string[];
  confidenceScore: number | null;
  updatedAt: string;
}

function OnboardingProgressSection({
  status,
  currentStep,
  completedSteps,
  confidenceScore,
  updatedAt,
}: OnboardingProgressProps) {
  return (
    <SectionCard>
      <SectionCardHeader
        title="Onboarding Progress"
        helperLabel={ONBOARDING_STATUS_LABELS[status]}
      />
      <div className="divide-border divide-y px-6">
        <DetailRow
          label="Status"
          value={ONBOARDING_STATUS_LABELS[status]}
          status={onboardingStatusVariant(status)}
        />
        <DetailRow label="Current step" value={currentStep} />
        <DetailRow
          label="Completed steps"
          value={completedSteps.length ? completedSteps.join(", ") : "None yet"}
        />
        {confidenceScore !== null && (
          <DetailRow
            label="AI confidence"
            value={`${Math.round(confidenceScore * 100)}%`}
            status={confidenceVariant(confidenceScore)}
          />
        )}
        <DetailRow label="Last activity" value={formatDateTime(updatedAt)} />
      </div>
    </SectionCard>
  );
}

// ---------------------------------------------------------------------------
// Regulatory verifications
// ---------------------------------------------------------------------------

interface VerificationSectionProps {
  verifications: RegulatoryVerificationRecord[];
  canOverride: boolean;
  onOverride: (verificationId: string) => void;
}

function VerificationSection({ verifications, canOverride, onOverride }: VerificationSectionProps) {
  return (
    <SectionCard>
      <SectionCardHeader
        title="Regulatory Verifications"
        helperLabel={summarizeVerificationStatus(verifications)}
      />
      {verifications.length === 0 ? (
        <p className="text-text-secondary px-6 py-6 text-sm">No verifications have been run yet.</p>
      ) : (
        <div className="divide-border divide-y px-6">
          {verifications.map((v) => (
            <VerificationRow
              key={v.id}
              record={v}
              canOverride={canOverride}
              onOverride={onOverride}
            />
          ))}
        </div>
      )}
    </SectionCard>
  );
}

interface VerificationRowProps {
  record: RegulatoryVerificationRecord;
  canOverride: boolean;
  onOverride: (verificationId: string) => void;
}

function VerificationRow({ record, canOverride, onOverride }: VerificationRowProps) {
  const value = record.identifier ?? "Not provided";
  const helperLabel = record.source ? record.source.toUpperCase() : undefined;
  const showOverride = canOverride && record.status === "warning";
  return (
    <div className="py-3">
      <DetailRow
        label={VERIFICATION_TYPE_LABELS[record.type]}
        value={value}
        status={verificationStatusVariant(record.status)}
        helperLabel={helperLabel}
      />
      {record.issues.length > 0 && (
        <ul className="text-error mt-1 list-disc pl-5 text-xs">
          {record.issues.map((issue, idx) => (
            <li key={idx}>{issue}</li>
          ))}
        </ul>
      )}
      {record.details && !record.issues.length && (
        <p className="text-text-secondary mt-1 pl-0 text-xs">{record.details}</p>
      )}
      {showOverride && (
        <div className="mt-2">
          <SecondaryButton onClick={() => onOverride(record.id)} className="px-4 py-1.5 text-xs">
            Override
          </SecondaryButton>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Submitted documents
// ---------------------------------------------------------------------------

function DocumentsSection({ documents }: { documents: SubmittedDocument[] }) {
  return (
    <SectionCard>
      <SectionCardHeader title="Submitted Documents" helperLabel={`${documents.length} files`} />
      {documents.length === 0 ? (
        <p className="text-text-secondary px-6 py-6 text-sm">No documents submitted yet.</p>
      ) : (
        <div className="divide-border divide-y px-6">
          {documents.map((doc) => (
            <DetailRow
              key={doc.id}
              label={doc.name}
              value={formatDate(doc.uploadedAt)}
              status={documentStatusVariant(doc.status)}
              helperLabel={DOCUMENT_STATUS_LABELS[doc.status]}
            />
          ))}
        </div>
      )}
    </SectionCard>
  );
}

// ---------------------------------------------------------------------------
// AI insights
// ---------------------------------------------------------------------------

function InsightsSection({ insights }: { insights: AIInsightItem[] }) {
  return (
    <SectionCard>
      <SectionCardHeader title="AI Insights" helperLabel={`${insights.length} insights`} />
      {insights.length === 0 ? (
        <p className="text-text-secondary px-6 py-6 text-sm">No insights generated yet.</p>
      ) : (
        <div className="divide-border flex flex-col divide-y">
          {insights.map((insight) => (
            <InsightBlock key={insight.id} insight={insight} />
          ))}
        </div>
      )}
    </SectionCard>
  );
}

function InsightBlock({ insight }: { insight: AIInsightItem }) {
  const confidencePct = Math.round(insight.confidence * 100);
  return (
    <div className="px-6 py-4">
      <div className="mb-2 flex items-center justify-between gap-4">
        <span className="text-text-primary text-sm font-semibold capitalize">{insight.type}</span>
        <span className="text-text-secondary text-xs uppercase tracking-wide">
          {confidencePct}% confidence
        </span>
      </div>
      <ul className="text-text-primary list-disc pl-5 text-sm">
        {insight.summaryBullets.map((bullet, idx) => (
          <li key={idx}>{bullet}</li>
        ))}
      </ul>
      <p className="text-text-secondary mt-2 text-xs">Source: {insight.source}</p>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Internal-only notes
// ---------------------------------------------------------------------------

function InternalNotesSection({
  internal,
  customerName,
}: {
  internal: CustomerReviewData["internal"];
  customerName: string;
}) {
  return (
    <SectionCard>
      <SectionCardHeader title="Internal Review Notes" helperLabel="Internal Only" />
      <div className="divide-border divide-y px-6">
        <DetailRow
          label="Risk profile"
          value={RISK_PROFILE_LABELS[internal.riskProfile]}
          status={riskProfileVariant(internal.riskProfile)}
        />
        <DetailRow label="Risk score" value={`${internal.riskScore} / 100`} />
        <div className="py-3">
          <p className="text-text-secondary mb-2 text-sm font-medium">Compliance notes</p>
          {internal.complianceNotes.length === 0 ? (
            <p className="text-text-secondary text-sm">No compliance notes on file.</p>
          ) : (
            <ul className="text-text-primary list-disc pl-5 text-sm">
              {internal.complianceNotes.map((note, idx) => (
                <li key={idx}>{note}</li>
              ))}
            </ul>
          )}
          <p className="text-text-secondary mt-3 text-xs italic">
            Visible to McKesson team only — not shown to {customerName}.
          </p>
        </div>
      </div>
    </SectionCard>
  );
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function onboardingStatusVariant(status: OnboardingStatus): StatusVariant {
  switch (status) {
    case "approved":
      return "success";
    case "rejected":
      return "error";
    case "in_review":
    case "submitted":
      return "warning";
    case "draft":
    default:
      return "pending";
  }
}

function verificationStatusVariant(status: VerificationStatus): StatusVariant {
  switch (status) {
    case "passed":
      return "success";
    case "warning":
      return "warning";
    case "failed":
      return "error";
    case "pending":
    default:
      return "pending";
  }
}

function documentStatusVariant(status: SubmittedDocument["status"]): StatusVariant {
  switch (status) {
    case "approved":
      return "success";
    case "rejected":
      return "error";
    case "processing":
      return "warning";
    case "received":
    default:
      return "pending";
  }
}

function riskProfileVariant(profile: "low" | "medium" | "high"): StatusVariant {
  switch (profile) {
    case "low":
      return "success";
    case "medium":
      return "warning";
    case "high":
      return "error";
  }
}

function confidenceVariant(score: number): StatusVariant {
  if (score >= 0.8) return "success";
  if (score >= 0.6) return "warning";
  return "error";
}

function summarizeVerificationStatus(records: RegulatoryVerificationRecord[]): string {
  if (records.length === 0) return "None";
  const counts = { passed: 0, warning: 0, failed: 0, pending: 0 } as Record<
    VerificationStatus,
    number
  >;
  for (const r of records) counts[r.status] += 1;
  const parts: string[] = [];
  if (counts.passed) parts.push(`${counts.passed} passed`);
  if (counts.warning) parts.push(`${counts.warning} warning`);
  if (counts.failed) parts.push(`${counts.failed} failed`);
  if (counts.pending) parts.push(`${counts.pending} pending`);
  return parts.join(" · ");
}

function formatCurrency(usd: number | null): string {
  if (usd === null) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(usd);
}

function formatDate(iso: string): string {
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(new Date(iso));
}

function formatDateTime(iso: string): string {
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(iso));
}
