import { ErrorIcon, Modal } from "@mckesson/ui";
import { useState } from "react";
import { useWorkflows } from "../../lib/wfConsoleApi";
import { ConsoleButton } from "./consoleParts";

/** An error as an icon; clicking it opens the error text in a popup. */
export function ErrorPopup({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        aria-label="Show the error"
        title="Show the error"
        onClick={() => setOpen(true)}
        className="text-error-text inline-flex cursor-pointer rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-700"
      >
        <ErrorIcon size={20} />
      </button>
      {open ? (
        <Modal open onClose={() => setOpen(false)} title="Error">
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words font-mono text-xs">
            {text}
          </pre>
          <div className="mt-3">
            <ConsoleButton onClick={() => setOpen(false)}>Close</ConsoleButton>
          </div>
        </Modal>
      ) : null}
    </>
  );
}

/** The onboarding the tab is limited to: its customer name and opportunity id. */
export function SelectedCase({ selectedId }: { selectedId: string }) {
  const list = useWorkflows(false);
  const found = list.data?.find((w) => w.onboarding_id === selectedId);
  if (!selectedId) return null;
  const unknown = list.isPending ? "..." : "unknown case";
  return (
    <span className="text-sm" title="This tab shows only the selected case">
      <b>Onboarding:</b>{" "}
      {found ? `${found.customer_name ?? found.opportunity_id} (${found.opportunity_id})` : unknown}
    </span>
  );
}
