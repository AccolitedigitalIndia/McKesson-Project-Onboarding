import { createRoute, redirect, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { Route as onboardingLayout, useOnboardingNav } from "./__layout";
import { ChatProgressHeader } from "../../components/onboarding/chat/ChatProgressHeader";
import { AgentBubble } from "../../components/onboarding/chat/AgentBubble";
import { ReviewChecklist } from "../../components/onboarding/review/ReviewChecklist";
import { ContractCard } from "../../components/onboarding/review/ContractCard";
import { ReviewBottomNav } from "../../components/onboarding/review/ReviewBottomNav";
import { SigningModal } from "../../components/onboarding/review/SigningModal";
import { SubmissionConfirmModal } from "../../components/onboarding/review/SubmissionConfirmModal";

const SUBMISSION_ID_RE = /^[a-zA-Z0-9\-_]{1,64}$/;

export const Route = createRoute({
  getParentRoute: () => onboardingLayout,
  path: "/review",
  validateSearch: (search: Record<string, unknown>) => ({
    customerId:
      typeof search.customerId === "string" && /^[a-zA-Z0-9\-_]{1,64}$/.test(search.customerId)
        ? search.customerId
        : "cust-patel-ophthalmology",
    submissionId:
      typeof search.submissionId === "string" && SUBMISSION_ID_RE.test(search.submissionId)
        ? search.submissionId
        : null,
  }),
  beforeLoad: ({ search }) => {
    if (!search.submissionId) {
      throw redirect({
        to: "/onboarding/chat",
        search: { customerId: search.customerId },
      });
    }
  },
  component: ReviewPage,
});

const REVIEW_CONTRACTS = [
  { id: "ach-auth", title: "ACH Authorization", canSign: true },
  { id: "credit-app", title: "Credit Application", canSign: true },
  {
    id: "gpo-commitment",
    title: "GPO/Manufacturer Commitment Letters",
    canSign: false,
    blockReason: "Your GPO enrollment form is not ready until you have a HIN number.",
  },
  { id: "enrollment-letters", title: "Enrollment / Declaration Letters", canSign: true },
  { id: "mid-utilization", title: "MID Utilization", canSign: true },
  { id: "distribution-agreement", title: "Distribution Agreement", canSign: true },
  { id: "technology-agreement", title: "Technology Agreement", canSign: true },
  { id: "required-contracts", title: "Required Contracts", canSign: true },
] as const;

// GPO contract excluded from count — blocked until HIN verification
const signableCount = REVIEW_CONTRACTS.filter((c) => c.canSign).length;

function ReviewPage() {
  const search = Route.useSearch();
  const { customerId } = search;
  const submissionId = search.submissionId as string;
  const navigate = useNavigate();
  const { customer } = useOnboardingNav();

  const [signedIds, setSignedIds] = useState<Set<string>>(new Set());
  const [activeContractId, setActiveContractId] = useState<string | null>(null);
  const [showConfirm, setShowConfirm] = useState(false);

  function handleSign(id: string) {
    setSignedIds((prev) => new Set(prev).add(id));
    setActiveContractId(null);
  }

  function handleSubmit() {
    setShowConfirm(true);
  }

  function handleGoToDashboard() {
    void navigate({ to: "/onboarding/execution-hub", search: { customerId, submissionId } });
  }

  const primaryContact = customer?.contacts.find((c) => c.role === "primary");
  const contactName = primaryContact
    ? `${primaryContact.firstName} ${primaryContact.lastName}`
    : "Your Rep";
  const signerName = contactName;
  const signerTitle = primaryContact?.title ?? undefined;

  const today = new Date().toLocaleDateString("en-US", {
    year: "numeric",
    month: "long",
    day: "numeric",
  });

  const percentComplete = Math.round((signedIds.size / signableCount) * 100);
  const submitEnabled = signedIds.size >= signableCount;

  const activeContract = activeContractId
    ? (REVIEW_CONTRACTS.find((c) => c.id === activeContractId) ?? null)
    : null;

  return (
    <div className="flex h-screen flex-col overflow-hidden">
      <ChatProgressHeader
        practiceName={customer?.businessInfo.legalName ?? ""}
        percentComplete={percentComplete}
        estimatedMinutes={Math.max(1, signableCount - signedIds.size)}
        contactName={contactName}
        stepLabel="Step 3 of 3 — Review and Sign"
      />

      <div className="flex flex-1 overflow-hidden">
        <aside className="bg-sidebar-gradient hidden w-[505px] shrink-0 flex-col gap-6 overflow-y-auto px-10 py-10 lg:flex">
          <ReviewChecklist
            contracts={REVIEW_CONTRACTS.map((c) => ({
              id: c.id,
              title: c.title,
              canSign: c.canSign,
            }))}
            signedIds={signedIds}
            activeContractId={activeContractId}
          />
        </aside>

        <div className="flex flex-1 flex-col overflow-hidden bg-white">
          <div className="flex-1 space-y-4 overflow-y-auto px-12 py-8">
            <AgentBubble
              text="It's time! Your documents are now ready for review. We've combined your paperwork into a single document. Select **Start** to review and add your signature."
              ctaDisabled={true}
            />
            <p className="text-xs text-amber-600">
              Signing is simulated and not legally binding in this prototype.
            </p>

            <div className="flex flex-col gap-4 pt-2">
              {REVIEW_CONTRACTS.map((contract) => (
                <ContractCard
                  key={contract.id}
                  contract={contract}
                  signed={signedIds.has(contract.id)}
                  isActive={activeContractId === contract.id}
                  signerName={signerName}
                  today={today}
                  onStartSigning={(id) => setActiveContractId(id)}
                />
              ))}
            </div>
          </div>
        </div>
      </div>

      <ReviewBottomNav
        onSaveExit={() => void navigate({ to: "/onboarding/welcome", search: { customerId } })}
        onSubmit={handleSubmit}
        submitEnabled={submitEnabled}
      />

      {activeContract && (
        <SigningModal
          contract={activeContract}
          signerName={signerName}
          signerTitle={signerTitle}
          today={today}
          onSign={handleSign}
          onClose={() => setActiveContractId(null)}
        />
      )}

      {showConfirm && <SubmissionConfirmModal onGoToDashboard={handleGoToDashboard} />}
    </div>
  );
}
