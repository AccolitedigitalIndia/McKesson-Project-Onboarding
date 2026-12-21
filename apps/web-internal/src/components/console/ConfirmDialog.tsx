import type { ReactNode } from "react";
import { Modal } from "@mckesson/ui";
import { ConsoleButton } from "./consoleParts";

/** Asks before a destructive or hard-to-undo action (delete a milestone, publish a version).
 *  Cancel comes first, so the dialog opens with focus on it: Enter or Space never confirms by
 *  accident. Escape cancels. The opener mounts it only while the question is open. */
export function ConfirmDialog({
  title,
  message,
  confirmLabel,
  onConfirm,
  onCancel,
}: {
  title: string;
  message: ReactNode;
  confirmLabel: string;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <Modal open onClose={onCancel} title={title} description={message}>
      <div className="mt-3 flex flex-wrap gap-2">
        <ConsoleButton onClick={onCancel}>Cancel</ConsoleButton>
        <ConsoleButton primary onClick={onConfirm}>
          {confirmLabel}
        </ConsoleButton>
      </div>
    </Modal>
  );
}
