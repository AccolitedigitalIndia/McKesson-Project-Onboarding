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
  // The picker is a search box with its matches listed below it. Nothing is chosen at first; the
  // chosen workflow's label stays in the box. ``query`` is what is being typed (null: not typing).
  const [query, setQuery] = useState<string | null>(null);
  const chosen = (items ?? []).find((w) => w.onboarding_id === selectedId);
  const words = (query ?? "").toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (items ?? []).filter((w) =>
    words.every((word) => w.label.toLowerCase().includes(word)),
  );
  const open = words.length > 0;

  function choose(id: string) {
    onSelect(id);
    setQuery(null); // the label of the chosen one stays in the box
  }

  // The chosen one left the list (trashed, or the database was reset): nothing is chosen.
  useEffect(() => {
    if (items && selectedId && !items.some((w) => w.onboarding_id === selectedId)) onSelect("");
  }, [items, selectedId, onSelect]);

  return (
    <div>
      <div className="relative mb-3 flex flex-wrap items-center gap-3">
        <label htmlFor="console-pick" className="font-semibold">
          Active workflow
        </label>
        <div className="relative min-w-80 flex-1">
          <input
            id="console-pick"
            type="search"
            role="combobox"
            aria-expanded={open}
            aria-controls="console-pick-list"
            aria-autocomplete="list"
            autoComplete="off"
            value={query ?? chosen?.label ?? ""}
            placeholder={
              list.isPending
                ? "(loading)"
                : items?.length
                  ? "Type a customer name or opportunity id"
                  : "(no workflows)"
            }
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Escape") setQuery(null);
              if (event.key === "Enter" && open && matches[0]) choose(matches[0].onboarding_id);
            }}
            className={inputClass + " w-full"}
          />
          {open ? (
            <ul
              id="console-pick-list"
              role="listbox"
              className="border-slate-40 absolute z-10 mt-1 max-h-72 w-full overflow-auto rounded border bg-white shadow"
            >
              {matches.length === 0 ? (
                <li className="text-slate-80 px-2 py-1 text-sm">(no workflow matches)</li>
              ) : (
                matches.map((w) => (
                  <li
                    key={w.onboarding_id}
                    role="option"
                    aria-selected={w.onboarding_id === selectedId}
                    onMouseDown={(event) => {
                      event.preventDefault(); // keep the box focused; the choice is made here
                      choose(w.onboarding_id);
                    }}
                    className="hover:bg-slate-10 cursor-pointer px-2 py-1 text-sm"
                  >
                    {w.label}
                  </li>
                ))
              )}
            </ul>
          ) : null}
        </div>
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
