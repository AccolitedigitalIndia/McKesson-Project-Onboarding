import { useEffect, useId, useRef, useState } from "react";
import filterIcon from "../../assets/icon-filter.svg";
import searchIcon from "../../assets/icon-search.svg";
import {
  SLA_LABELS,
  SLA_STATUSES,
  TEAMS,
  type SlaStatus,
  type Team,
} from "../../lib/mockDashboardData";
import { hasActiveFilter, type AccountFilters, EMPTY_FILTERS } from "../../lib/accountList";

// Source: Figma "Table Nav + Filters" (135:46909) — Filter By pill, customer
// search, and the Table / Cards toggle.

export type AccountView = "table" | "cards";

interface AccountToolbarProps {
  filters: AccountFilters;
  onFiltersChange: (filters: AccountFilters) => void;
  view: AccountView;
  onViewChange: (view: AccountView) => void;
}

const PILL = "border-[0.5px] border-primary/25";

export function AccountToolbar({
  filters,
  onFiltersChange,
  view,
  onViewChange,
}: AccountToolbarProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <FilterMenu filters={filters} onFiltersChange={onFiltersChange} />
        <label
          className={`${PILL} flex h-10 w-full items-center gap-[5px] rounded-3xl bg-white py-1.5 pl-4 pr-2 focus-within:border-primary sm:w-[273px]`}
        >
          <img src={searchIcon} alt="" aria-hidden="true" className="size-4 shrink-0" />
          <span className="sr-only">Search by customer</span>
          <input
            type="search"
            value={filters.query}
            onChange={(e) => onFiltersChange({ ...filters, query: e.target.value })}
            placeholder="Search by customer"
            className="w-full bg-transparent text-sm leading-[21px] text-[#4e4e4e] outline-none placeholder:text-[#4e4e4e]"
          />
        </label>
      </div>

      <div role="group" aria-label="Dashboard view" className={`${PILL} flex items-center gap-1.5 rounded-[48px] bg-white p-1`}>
        {(["table", "cards"] as const).map((v) => (
          <button
            key={v}
            type="button"
            aria-pressed={view === v}
            onClick={() => onViewChange(v)}
            className={`h-8 cursor-pointer rounded-full px-4 text-xs font-medium capitalize leading-[14px] transition-colors duration-150 ${
              view === v ? "bg-primary text-white" : "text-primary hover:bg-primary/10"
            }`}
          >
            {v}
          </button>
        ))}
      </div>
    </div>
  );
}

function FilterMenu({
  filters,
  onFiltersChange,
}: {
  filters: AccountFilters;
  onFiltersChange: (filters: AccountFilters) => void;
}) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  const active = hasActiveFilter({ ...filters, query: "" });

  useEffect(() => {
    if (!open) return;
    function onPointerDown(e: MouseEvent) {
      if (!containerRef.current?.contains(e.target as Node)) setOpen(false);
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
      }
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div ref={containerRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen((o) => !o)}
        className={`${PILL} flex h-10 cursor-pointer items-center gap-2 rounded-full bg-white px-4 py-2 text-sm font-medium leading-[21px] text-primary transition-colors duration-150 hover:bg-primary/5 ${
          active ? "border-primary bg-primary/5" : ""
        }`}
      >
        <img src={filterIcon} alt="" aria-hidden="true" className="size-4" />
        Filter By
        {active && <span className="size-2 rounded-full bg-primary" aria-label="Filters applied" />}
      </button>

      {open && (
        <div
          id={menuId}
          className="absolute left-0 z-20 mt-2 w-72 rounded-[12px] border border-border bg-surface p-4 shadow-lg"
        >
          <FilterGroup<SlaStatus>
            legend="SLA status"
            value={filters.sla}
            options={SLA_STATUSES.map((s) => ({ value: s, label: SLA_LABELS[s] }))}
            onChange={(sla) => onFiltersChange({ ...filters, sla })}
          />
          <FilterGroup<Team>
            legend="Blocked by team"
            value={filters.team}
            options={TEAMS.map((t) => ({ value: t, label: t }))}
            onChange={(team) => onFiltersChange({ ...filters, team })}
          />
          <button
            type="button"
            onClick={() => onFiltersChange({ ...EMPTY_FILTERS, query: filters.query })}
            disabled={!active}
            className="mt-1 cursor-pointer text-sm font-medium text-primary hover:underline disabled:cursor-not-allowed disabled:opacity-40 disabled:no-underline"
          >
            Clear filters
          </button>
        </div>
      )}
    </div>
  );
}

function FilterGroup<T extends string>({
  legend,
  value,
  options,
  onChange,
}: {
  legend: string;
  value: T | null;
  options: Array<{ value: T; label: string }>;
  onChange: (value: T | null) => void;
}) {
  return (
    <fieldset className="mb-4 flex flex-col gap-1.5">
      <legend className="mb-1 text-xs font-semibold uppercase tracking-[1.4px] text-text-secondary">
        {legend}
      </legend>
      <div className="flex flex-wrap gap-2">
        {options.map((opt) => {
          const selected = value === opt.value;
          return (
            <button
              key={opt.value}
              type="button"
              aria-pressed={selected}
              onClick={() => onChange(selected ? null : opt.value)}
              className={`cursor-pointer rounded-full border px-3 py-1 text-xs font-medium transition-colors duration-150 ${
                selected
                  ? "border-primary bg-primary text-white"
                  : "border-primary/25 text-primary hover:bg-primary/10"
              }`}
            >
              {opt.label}
            </button>
          );
        })}
      </div>
    </fieldset>
  );
}
