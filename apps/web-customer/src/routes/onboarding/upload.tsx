import { createRoute, redirect, useNavigate } from "@tanstack/react-router";
import { useCallback, useState } from "react";
import type { RequirementsConfigItem } from "@mckesson/api-types";
import { Route as onboardingLayout, useOnboardingNav } from "./__layout";
import { useSaveDraft } from "../../hooks/onboarding/useSaveDraft";
import { ApiError } from "../../services/onboardingApi";
import { DocumentUploadSection } from "../../components/onboarding/DocumentUploadSection";
import { ChatProgressHeader } from "../../components/onboarding/chat/ChatProgressHeader";
import { UploadChecklist } from "../../components/onboarding/upload/UploadChecklist";
import { UploadBottomNav } from "../../components/onboarding/upload/UploadBottomNav";
import type { UploadPhase } from "../../hooks/onboarding/useDocumentUpload";

const SUBMISSION_ID_RE = /^[a-zA-Z0-9\-_]{1,64}$/;

export const Route = createRoute({
  getParentRoute: () => onboardingLayout,
  path: "/upload",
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
  component: UploadPage,
});

const UPLOAD_DOCUMENTS = [
  {
    id: "digital-credit-app",
    title: "Digital Credit Application",
    whereToFind: "Provided by your McKesson onboarding representative",
    whyNeeded: "Required to establish credit terms and initiate your McKesson account.",
    category: "financial_documentation" as const,
  },
  {
    id: "dba-confirmation",
    title: "DBA Confirmation",
    whereToFind: "Secretary of State filing or county clerk office where your DBA is registered",
    whyNeeded: "Confirms your registered 'Doing Business As' name for account setup.",
    category: "regulatory_verification" as const,
  },
  {
    id: "specialty-confirmation",
    title: "Specialty",
    whereToFind: "Your practice management system or McKesson onboarding representative",
    whyNeeded: "Confirms your specialty or line of business for account configuration.",
    category: "regulatory_verification" as const,
  },
  {
    id: "state-medical-license",
    title: "State Medical License",
    whereToFind: "State medical or pharmacy licensing board portal",
    whyNeeded: "Required to verify your active state license for pharmaceutical distribution.",
    category: "regulatory_verification" as const,
  },
  {
    id: "dea-registration",
    title: "DEA Registration",
    whereToFind: "DEA Diversion Control Division website or your DEA certificate",
    whyNeeded: "Required for controlled substance ordering and regulatory compliance.",
    category: "regulatory_verification" as const,
  },
  {
    id: "npi",
    title: "NPI (National Provider Identifier)",
    whereToFind: "NPPES NPI Registry (npiregistry.cms.hhs.gov) or your credentialing office",
    whyNeeded: "Required to verify your National Provider Identifier for provider identification.",
    category: "regulatory_verification" as const,
  },
  {
    id: "gln",
    title: "GLN (Global Location Number)",
    whereToFind: "GS1 US registry or your current wholesaler account documentation",
    whyNeeded: "Used to identify your location within the pharmaceutical supply chain.",
    category: "regulatory_verification" as const,
  },
] satisfies Array<{
  id: string;
  title: string;
  whereToFind: string;
  whyNeeded: string;
  category: RequirementsConfigItem["category"];
}>;

function docToRequirement(doc: (typeof UPLOAD_DOCUMENTS)[number]): RequirementsConfigItem {
  return {
    id: doc.id,
    label: doc.title,
    description: doc.whyNeeded,
    scopeNote: doc.whereToFind,
    category: doc.category,
    fieldRef: null,
    required: true,
    preselected: true,
    appliesToArchetypes: [],
  };
}

function UploadPage() {
  const search = Route.useSearch();
  const { customerId } = search;
  // beforeLoad redirects when submissionId is null, so it's always a string here
  const submissionId = search.submissionId as string;
  const navigate = useNavigate();
  const { customer } = useOnboardingNav();
  const saveDraft = useSaveDraft();

  const [uploadedIds, setUploadedIds] = useState<Set<string>>(new Set());
  const [submitError, setSubmitError] = useState<string | null>(null);

  const handleStatusChange = useCallback((docId: string, phase: UploadPhase) => {
    if (phase === "ready") {
      setUploadedIds((prev) => new Set(prev).add(docId));
    }
  }, []);

  async function handleContinue() {
    setSubmitError(null);
    try {
      try {
        await saveDraft.mutateAsync({
          customerId,
          step: "documents",
          data: {},
          documents: [...uploadedIds],
        });
      } catch (err) {
        // 409 means the session is already submitted — /submit is idempotent so proceed
        if (!(err instanceof ApiError && err.status === 409)) throw err;
      }
      void navigate({
        to: "/onboarding/review",
        search: { customerId, submissionId },
      });
    } catch {
      setSubmitError("Something went wrong saving your progress. Please try again.");
    }
  }

  const primaryContact = customer?.contacts.find((c) => c.role === "primary");
  const contactName = primaryContact
    ? `${primaryContact.firstName} ${primaryContact.lastName}`
    : "Your Rep";

  const percentComplete = Math.round((uploadedIds.size / UPLOAD_DOCUMENTS.length) * 100);
  const estimatedMinutes = Math.max(1, 20 - uploadedIds.size * 2);
  return (
    <div className="flex h-screen flex-col overflow-hidden">
      <ChatProgressHeader
        practiceName={customer?.businessInfo.legalName ?? ""}
        percentComplete={percentComplete}
        estimatedMinutes={estimatedMinutes}
        contactName={contactName}
        stepLabel="Step 2 of 3 — Document Uploading"
      />

      <div className="flex flex-1 overflow-hidden">
        {/* Left sidebar */}
        <aside className="bg-sidebar-gradient hidden w-[505px] shrink-0 flex-col gap-6 overflow-y-auto px-10 py-10 lg:flex">
          <UploadChecklist
            documents={UPLOAD_DOCUMENTS.map((d) => ({ id: d.id, title: d.title }))}
            uploadedIds={uploadedIds}
          />
        </aside>

        {/* Main upload area */}
        <div className="flex flex-1 flex-col overflow-hidden bg-white">
          <div className="flex-1 overflow-y-auto px-12 py-8">
            <div className="mb-6">
              <h2 className="text-xl font-bold text-gray-900">Document Uploading</h2>
              <p className="text-text-secondary mt-1 text-sm">
                The following documents are required. You can upload one or multiple files at a
                time.
              </p>
            </div>

            <div className="flex flex-col gap-6">
              {UPLOAD_DOCUMENTS.map((doc) => (
                <UploadDocumentCard
                  key={doc.id}
                  doc={doc}
                  customerId={customerId}
                  onStatusChange={handleStatusChange}
                />
              ))}
            </div>
          </div>
        </div>
      </div>

      {submitError && (
        <p role="alert" className="shrink-0 bg-red-50 px-8 py-2 text-center text-sm text-red-700">
          {submitError}
        </p>
      )}
      <UploadBottomNav
        onSaveExit={() => void navigate({ to: "/onboarding/welcome", search: { customerId } })}
        // PoC: requires only one upload to proceed; production should enforce all required docs
        continueEnabled={uploadedIds.size > 0}
        onContinue={() => {
          void handleContinue();
        }}
        isBusy={saveDraft.isPending}
      />
    </div>
  );
}

interface UploadDocumentCardProps {
  doc: (typeof UPLOAD_DOCUMENTS)[number];
  customerId: string;
  onStatusChange: (docId: string, phase: UploadPhase) => void;
}

function UploadDocumentCard({ doc, customerId, onStatusChange }: UploadDocumentCardProps) {
  const handleChange = useCallback(
    (phase: UploadPhase) => onStatusChange(doc.id, phase),
    [doc.id, onStatusChange],
  );

  return (
    <div>
      <h3 className="mb-2 text-sm font-semibold text-gray-900">{doc.title}</h3>
      <DocumentUploadSection
        customerId={customerId}
        requirement={docToRequirement(doc)}
        onStatusChange={handleChange}
      />
    </div>
  );
}
