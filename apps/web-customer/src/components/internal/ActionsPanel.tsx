import { useState } from "react";
import type { InternalActionType, OnboardingStatus } from "@mckesson/api-types";
import { Banner, PrimaryButton, SecondaryButton } from "../common";
import { ApiError } from "../../services/onboardingApi";
import { usePostAction } from "../../hooks/onboarding";
import { ActionNoteModal } from "./ActionNoteModal";

// Onboarding statuses where the customer has reached a terminal state and
// further reviewer actions would race the server's idempotency check.
// The action endpoint returns 409 in these cases; the disabled gate keeps
// the UI from sending requests that are predestined to fail. "blocked" is
// included for forward-compatibility with the place_hold terminal state
// that maps to that label in the pipeline overlay; it isn't currently part
// of OnboardingStatus, hence the readonly string[] typing on the list.
const TERMINAL_STATUSES: readonly string[] = ["approved", "rejected", "blocked"];

interface ActionsPanelProps {
  submissionId: string | null;
  onboardingStatus: OnboardingStatus;
}

interface ModalState {
  actionType: InternalActionType;
  verificationId?: string;
}

export function ActionsPanel({ submissionId, onboardingStatus }: ActionsPanelProps) {
  const [modal, setModal] = useState<ModalState | null>(null);
  const [bannerDismissed, setBannerDismissed] = useState(false);
  const mutation = usePostAction();

  // No submission yet -> render the panel as a disabled placeholder so
  // reviewers know action controls live here once the customer submits,
  // rather than wondering whether the buttons should be visible at all.
  if (submissionId === null) {
    return (
      <div className="bg-surface rounded-card border-border flex flex-col gap-3 border p-4">
        <div className="flex flex-col gap-1">
          <span className="text-text-primary text-sm font-semibold">Reviewer actions</span>
          <span className="text-text-secondary text-xs">
            Customer hasn't submitted onboarding yet - actions will appear once a submission exists.
          </span>
        </div>
      </div>
    );
  }

  const isTerminal = TERMINAL_STATUSES.includes(onboardingStatus);

  // Surface 409s at the panel level so a race-condition error remains visible
  // after the modal closes. Other statuses render in the modal banner where
  // the user's attention already is.
  const conflictMessage =
    !bannerDismissed &&
    !modal &&
    mutation.error instanceof ApiError &&
    mutation.error.status === 409
      ? mutation.error.message
      : null;

  const openModal = (actionType: InternalActionType) => {
    setBannerDismissed(false);
    setModal({ actionType });
  };

  return (
    <div className="bg-surface rounded-card border-border flex flex-col gap-3 border p-4">
      <div className="flex flex-col gap-1">
        <span className="text-text-primary text-sm font-semibold">Reviewer actions</span>
        <span className="text-text-secondary text-xs">
          Decision applies to the active submission.
        </span>
      </div>

      {conflictMessage && (
        <Banner
          variant="warning"
          title="Action conflict"
          message={conflictMessage}
          onDismiss={() => setBannerDismissed(true)}
        />
      )}

      <div className="flex flex-wrap gap-3">
        <PrimaryButton onClick={() => openModal("approve")} disabled={isTerminal}>
          Approve
        </PrimaryButton>
        <SecondaryButton onClick={() => openModal("request_info")} disabled={isTerminal}>
          Request Info
        </SecondaryButton>
        <SecondaryButton
          onClick={() => openModal("place_hold")}
          disabled={isTerminal}
          className="border-warning text-warning-text hover:bg-warning-bg focus-visible:ring-warning"
        >
          Place Hold
        </SecondaryButton>
      </div>

      <ActionNoteModal
        isOpen={modal !== null}
        onClose={() => setModal(null)}
        actionType={modal?.actionType ?? "approve"}
        submissionId={submissionId}
        verificationId={modal?.verificationId}
        mutation={mutation}
      />
    </div>
  );
}
