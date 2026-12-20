import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useConsoleKey, useWorkflows } from "../../lib/wfConsoleApi";
import { ConsoleButton, Muted, Problem, errorText, inputClass } from "./consoleParts";
import { WorkflowDetailView } from "./WorkflowDetailView";

/** The onboarding picker, and the chosen one's detail. The choice lives in the page: the Inbox and
 *  Outbox tabs can show only that onboarding. */
export function WorkflowsTab({
  selectedId,
  onSelect,
  selectedSteps,
  onSelectSteps,
}: {
  selectedId: string;
  onSelect: (id: string) => void;
  /** The steps the detail shows (held by the page so the Action Register tab follows them). */
  selectedSteps?: ReadonlySet<string>;
  onSelectSteps?: (next: ReadonlySet<string>) => void;
}) {
  const queryClient = useQueryClient();
  const consoleKey = useConsoleKey();
  const [showTrashed, setShowTrashed] = useState(false);
  const list = useWorkflows(showTrashed);
  const items = list.data;

  // Nothing chosen, or the chosen one left the list (trashed, or the database was reset): the first.
  useEffect(() => {
    if (!items) return;
    if (!items.some((w) => w.onboarding_id === selectedId)) onSelect(items[0]?.onboarding_id ?? "");
  }, [items, selectedId, onSelect]);

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <label htmlFor="console-pick" className="font-semibold">
          Active workflow
        </label>
        <select
          id="console-pick"
          value={selectedId}
          onChange={(event) => onSelect(event.target.value)}
          className={inputClass + " min-w-80"}
        >
          <option value="">
            {list.isPending
              ? "(loading)"
              : items?.length
                ? "- choose a workflow -"
                : "(no workflows)"}
          </option>
          {(items ?? []).map((w) => (
            <option key={w.onboarding_id} value={w.onboarding_id}>
              {w.label}
            </option>
          ))}
        </select>
        <ConsoleButton onClick={() => void queryClient.invalidateQueries({ queryKey: consoleKey })}>
          Refresh
        </ConsoleButton>
        <label
          className="text-slate-80 text-sm"
          title="A cancelled case moved to the trash is hidden from the list; nothing is deleted"
        >
          <input
            type="checkbox"
            checked={showTrashed}
            onChange={(event) => setShowTrashed(event.target.checked)}
          />{" "}
          Show trashed
        </label>
      </div>
      {/* The untrashed list is the page's own probe: its failure is already shown, with a retry,
          above the tabs, so only the trash list reports its own error here. */}
      {list.isError && showTrashed ? <Problem>{errorText(list.error)}</Problem> : null}
      {selectedId ? (
        <WorkflowDetailView
          key={selectedId}
          onboardingId={selectedId}
          selected={selectedSteps}
          onSelect={onSelectSteps}
          onGone={() => {
            onSelect("");
            void queryClient.invalidateQueries({ queryKey: consoleKey });
          }}
        />
      ) : list.isSuccess ? (
        <Muted>Pick a workflow, or start one in the "Start an onboarding" tab.</Muted>
      ) : null}
    </div>
  );
}
