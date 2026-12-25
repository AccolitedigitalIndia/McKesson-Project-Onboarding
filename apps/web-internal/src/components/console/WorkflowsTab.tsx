import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useConsoleKey, useWorkflows } from "../../lib/wfConsoleApi";
import { ConsoleButton, Muted, Problem, errorText, inputClass } from "./consoleParts";
import { WorkflowDetailView } from "./WorkflowDetailView";

/** What the picker shows and searches: the customer name, then the label. */
function pickText(w: { customer_name?: string | null; label: string }): string {
  return w.customer_name ? `${w.customer_name} | ${w.label}` : w.label;
}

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
  const [activeIndex, setActiveIndex] = useState(0);
  const chosen = (items ?? []).find((w) => w.onboarding_id === selectedId);
  const words = (query ?? "").toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (items ?? []).filter((w) =>
    words.every((word) => pickText(w).toLowerCase().includes(word)),
  );
  const open = words.length > 0;
  const active = Math.min(activeIndex, Math.max(matches.length - 1, 0));
  const activeId =
    open && matches[active] ? `console-pick-opt-${matches[active].onboarding_id}` : undefined;

  function choose(id: string) {
    onSelect(id);
    setQuery(null); // the label of the chosen one stays in the box
  }

  // The chosen one left the list (trashed, or the database was reset): nothing is chosen. Only a
  // fresh list says so: right after a start the cached list is older than the new onboarding, and
  // judging by it would drop the selection the Start tab just made.
  useEffect(() => {
    if (
      !list.isFetching &&
      items &&
      selectedId &&
      !items.some((w) => w.onboarding_id === selectedId)
    )
      onSelect("");
  }, [list.isFetching, items, selectedId, onSelect]);

  return (
    <div>
      <div className="relative mb-3 flex flex-wrap items-center gap-3">
        <label htmlFor="console-pick" className="font-semibold">
          Active Cases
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
            value={query ?? (chosen ? pickText(chosen) : "")}
            aria-activedescendant={activeId}
            placeholder={
              list.isPending
                ? "(loading)"
                : items?.length
                  ? "Type a customer name or opportunity id"
                  : "(no workflows)"
            }
            onChange={(event) => {
              setQuery(event.target.value);
              setActiveIndex(0);
            }}
            onBlur={() => setQuery(null)}
            onKeyDown={(event) => {
              if (event.key === "Escape") setQuery(null);
              if (event.key === "ArrowDown" && open) {
                event.preventDefault();
                setActiveIndex(Math.min(active + 1, matches.length - 1));
              }
              if (event.key === "ArrowUp" && open) {
                event.preventDefault();
                setActiveIndex(Math.max(active - 1, 0));
              }
              if (event.key === "Enter" && open && matches[active]) {
                event.preventDefault();
                choose(matches[active].onboarding_id);
              }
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
                matches.map((w, index) => (
                  <li
                    key={w.onboarding_id}
                    id={`console-pick-opt-${w.onboarding_id}`}
                    role="option"
                    aria-selected={w.onboarding_id === selectedId}
                    onMouseDown={(event) => {
                      event.preventDefault(); // keep the box focused; the choice is made here
                      choose(w.onboarding_id);
                    }}
                    className={
                      "hover:bg-slate-10 cursor-pointer px-2 py-1 text-sm" +
                      (index === active
                        ? " bg-slate-10 border-l-4 border-l-sky-700 font-medium"
                        : " border-l-4 border-l-transparent")
                    }
                  >
                    {pickText(w)}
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
