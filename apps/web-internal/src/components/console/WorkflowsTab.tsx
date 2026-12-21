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
  // Search: the options whose label has every word typed (case ignored); the chosen one stays.
  const [search, setSearch] = useState("");
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = (items ?? []).filter(
    (w) =>
      w.onboarding_id === selectedId || words.every((word) => w.label.toLowerCase().includes(word)),
  );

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
        <input
          type="search"
          value={search}
          onChange={(event) => {
            const value = event.target.value;
            setSearch(value);
            // exactly one workflow matches: it is chosen
            const typed = value.toLowerCase().split(/\s+/).filter(Boolean);
            const found = (items ?? []).filter((w) =>
              typed.every((word) => w.label.toLowerCase().includes(word)),
            );
            if (typed.length && found.length === 1) onSelect(found[0]!.onboarding_id);
          }}
          placeholder="Search workflows"
          aria-label="Search workflows"
          className={inputClass + " w-56"}
        />
        <select
          id="console-pick"
          value={selectedId}
          // while searching, the matches are shown as a list, not hidden in a closed dropdown
          size={words.length ? Math.min(8, shown.length + 1) : undefined}
          onChange={(event) => onSelect(event.target.value)}
          className={inputClass + " min-w-80"}
        >
          <option value="">
            {list.isPending
              ? "(loading)"
              : items?.length
                ? words.length && shown.length === 0
                  ? "(no workflow matches)"
                  : "- choose a workflow -"
                : "(no workflows)"}
          </option>
          {shown.map((w) => (
            <option key={w.onboarding_id} value={w.onboarding_id}>
              {w.label}
            </option>
          ))}
        </select>
        {words.length && items ? (
          <span className="text-slate-80 text-sm">
            {shown.length} of {items.length}
          </span>
        ) : null}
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
