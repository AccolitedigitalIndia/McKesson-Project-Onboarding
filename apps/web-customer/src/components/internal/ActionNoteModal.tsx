import { useEffect, useId, useRef, useState } from "react";
import type { InternalActionRequest, InternalActionType } from "@lasso/api-types";
import { Banner, PrimaryButton, SecondaryButton } from "../common";
import type { UsePostActionResult } from "../../hooks/onboarding";

const NOTE_MAX = 2000;

const TITLE: Record<InternalActionType, string> = {
  approve: "Approve customer",
  request_info: "Request more information",
  place_hold: "Place customer on hold",
  override_warning: "Override verification warning",
};

const CONFIRM_LABEL: Record<InternalActionType, string> = {
  approve: "Approve",
  request_info: "Send request",
  place_hold: "Place on hold",
  override_warning: "Override",
};

const HELPER: Record<InternalActionType, string> = {
  approve: "An optional internal note will be attached to the audit trail.",
  request_info: "Describe what's missing — the note is shared with the customer.",
  place_hold: "Explain why the account is being held — visible to internal reviewers.",
  override_warning: "Document the rationale for overriding this regulatory warning.",
};

interface ActionNoteModalProps {
  isOpen: boolean;
  onClose: () => void;
  actionType: InternalActionType;
  submissionId: string;
  /** Required when actionType === "override_warning"; ignored otherwise. */
  verificationId?: string;
  /**
   * Mutation hook lifted to ActionsPanel so 409 errors can persist at the
   * panel level after the modal closes (e.g. for race-condition feedback).
   */
  mutation: UsePostActionResult;
}

export function ActionNoteModal({
  isOpen,
  onClose,
  actionType,
  submissionId,
  verificationId,
  mutation,
}: ActionNoteModalProps) {
  const [note, setNote] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const titleId = useId();

  const noteRequired = actionType !== "approve";
  const trimmed = note.trim();
  const canConfirm = noteRequired ? trimmed.length > 0 : true;
  const overLimit = note.length > NOTE_MAX;

  // Reset state every time the modal opens so a previous attempt's note or
  // error doesn't leak into the next action. Only `isOpen` and the stable
  // `mutation.reset` reference participate — adding the full `mutation`
  // object would re-run this on every cache update.
  const resetMutation = mutation.reset;
  useEffect(() => {
    if (isOpen) {
      setNote("");
      resetMutation();
      // Autofocus after the dialog mounts. requestAnimationFrame avoids a
      // race with the initial render — focus() before the textarea is in
      // the DOM is a no-op.
      requestAnimationFrame(() => textareaRef.current?.focus());
    }
  }, [isOpen, resetMutation]);

  if (!isOpen) return null;

  const handleConfirm = () => {
    if (!canConfirm || overLimit || mutation.isPending) return;

    const body = buildActionBody(actionType, note, verificationId);
    if (!body) return;

    mutation.mutate(
      { submissionId, body },
      {
        onSuccess: () => {
          onClose();
        },
      },
    );
  };

  const errorMessage = mutation.error?.message ?? null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4 py-8"
      onClick={(e) => {
        if (e.target === e.currentTarget && !mutation.isPending) onClose();
      }}
    >
      <div className="bg-surface rounded-card flex w-full max-w-md flex-col gap-4 p-6 shadow-xl">
        <div className="flex flex-col gap-1">
          <h2 id={titleId} className="text-text-primary text-lg font-semibold">
            {TITLE[actionType]}
          </h2>
          <p className="text-text-secondary text-sm">{HELPER[actionType]}</p>
        </div>

        {errorMessage && <Banner variant="error" title="Action failed" message={errorMessage} />}

        <label className="flex flex-col gap-1.5">
          <span className="text-text-primary text-sm font-medium">
            Note{noteRequired ? "" : " (optional)"}
          </span>
          <textarea
            ref={textareaRef}
            className="border-border rounded-inner bg-surface text-text-primary focus:border-primary focus:ring-primary min-h-[120px] resize-y border px-3 py-2 text-sm focus:outline-none focus:ring-1"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            disabled={mutation.isPending}
            maxLength={NOTE_MAX}
          />
          <span
            className={["self-end text-xs", overLimit ? "text-error" : "text-text-secondary"].join(
              " ",
            )}
          >
            {note.length}/{NOTE_MAX}
          </span>
        </label>

        <div className="flex justify-end gap-3">
          <SecondaryButton onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </SecondaryButton>
          <PrimaryButton
            onClick={handleConfirm}
            disabled={!canConfirm || overLimit || mutation.isPending}
          >
            {mutation.isPending ? "Submitting…" : CONFIRM_LABEL[actionType]}
          </PrimaryButton>
        </div>
      </div>
    </div>
  );
}

// Build the discriminated-union body the backend expects. Approve normalizes
// an empty note to null so the audit log reads "no note" rather than "".
function buildActionBody(
  actionType: InternalActionType,
  note: string,
  verificationId: string | undefined,
): InternalActionRequest | null {
  const trimmed = note.trim();
  switch (actionType) {
    case "approve":
      return { actionType: "approve", note: trimmed.length > 0 ? trimmed : null };
    case "request_info":
      return { actionType: "request_info", note: trimmed };
    case "place_hold":
      return { actionType: "place_hold", note: trimmed };
    case "override_warning":
      // verificationId is required by the schema. The caller always passes
      // one for warning rows, but guard so a missing prop fails closed
      // instead of producing a 422.
      if (!verificationId) return null;
      return { actionType: "override_warning", note: trimmed, verificationId };
  }
}
