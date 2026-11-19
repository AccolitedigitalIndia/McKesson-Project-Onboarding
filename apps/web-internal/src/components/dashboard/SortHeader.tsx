import type { SortKey, SortState } from "../../lib/accountList";
import { ChevronDownIcon, ChevronUpIcon } from "./icons";

export const SORT_COLUMNS: Array<{ key: SortKey; label: string }> = [
  { key: "practice", label: "Practice" },
  { key: "priority", label: "Priority" },
  { key: "progress", label: "Progress" },
  { key: "sla", label: "SLA" },
  { key: "blocker", label: "Top Blockers" },
  { key: "goLive", label: "Go-Live" },
];

interface SortButtonProps {
  sortKey: SortKey;
  label: string;
  sort: SortState | null;
  onSort: (key: SortKey) => void;
}

/** Column header / sort control (Figma "Button & Link" 135:46926). */
export function SortButton({ sortKey, label, sort, onSort }: SortButtonProps) {
  const active = sort?.key === sortKey ? sort : null;
  return (
    <button
      type="button"
      onClick={() => onSort(sortKey)}
      className="flex cursor-pointer items-center gap-1 rounded-full py-2 text-xs font-medium leading-[14px] text-primary hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
    >
      {label}
      {active?.direction === "asc" ? (
        <ChevronUpIcon className="size-3.5" />
      ) : (
        <ChevronDownIcon className={`size-3.5 ${active ? "" : "opacity-70"}`} />
      )}
    </button>
  );
}

export function ariaSort(sort: SortState | null, key: SortKey): "ascending" | "descending" | "none" {
  if (sort?.key !== key) return "none";
  return sort.direction === "asc" ? "ascending" : "descending";
}
