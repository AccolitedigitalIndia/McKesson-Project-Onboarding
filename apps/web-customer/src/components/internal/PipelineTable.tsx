import { useMemo, useState } from "react";
import { Link } from "@tanstack/react-router";
import {
  PIPELINE_STATUSES,
  STATUS_LABELS,
  type PipelineCustomer,
  type PipelineStatus,
} from "../../lib/internal/mockPipelineData";

// Visual language sourced from Figma frame 1305:33693 (dashboard Section Table):
// dark-slate header row, rounded-[20px] container, status icons per row, and a
// chevron-right drill-in. The task spec calls for 5 columns (name, current step,
// status, assignee, last activity); the Figma design ships 12
// richer columns we intentionally don't build here — the simpler schema keeps
// the PoC demo-focused and aligns with the "Depends on: I1.1" service layer.

interface PipelineTableProps {
  customers: PipelineCustomer[];
}

type SortKey = "name" | "status" | "lastActivityAt";
type SortDirection = "asc" | "desc";

interface SortState {
  key: SortKey;
  direction: SortDirection;
}

export function PipelineTable({ customers }: PipelineTableProps) {
  const [statusFilter, setStatusFilter] = useState<PipelineStatus | "all">("all");
  const [sort, setSort] = useState<SortState>({ key: "lastActivityAt", direction: "desc" });

  const visible = useMemo(() => {
    const filtered = customers.filter((c) => {
      if (statusFilter !== "all" && c.status !== statusFilter) return false;
      return true;
    });
    return [...filtered].sort((a, b) => compare(a, b, sort));
  }, [customers, statusFilter, sort]);

  const onSort = (key: SortKey) =>
    setSort((prev) =>
      prev.key === key
        ? { key, direction: prev.direction === "asc" ? "desc" : "asc" }
        : { key, direction: "asc" },
    );

  return (
    <div className="flex flex-col gap-4">
      {/* Filter bar */}
      <div className="flex flex-wrap items-center gap-3">
        <FilterSelect<PipelineStatus | "all">
          label="Status"
          value={statusFilter}
          onChange={setStatusFilter}
          options={[
            { value: "all", label: "All statuses" },
            ...PIPELINE_STATUSES.map((s) => ({ value: s, label: STATUS_LABELS[s] })),
          ]}
        />
        <p className="text-text-secondary ml-auto text-sm">
          {visible.length} of {customers.length} {customers.length === 1 ? "customer" : "customers"}
        </p>
      </div>

      {/* Table */}
      <div className="bg-surface rounded-card border-border overflow-hidden border">
        <table className="w-full border-collapse text-left">
          <thead>
            <tr className="bg-slate text-white">
              <SortableHeader label="Customer" sortKey="name" sort={sort} onSort={onSort} />
              <StaticHeader label="Current Step" />
              <SortableHeader label="Status" sortKey="status" sort={sort} onSort={onSort} />
              <StaticHeader label="Assigned To" />
              <SortableHeader
                label="Last Activity"
                sortKey="lastActivityAt"
                sort={sort}
                onSort={onSort}
              />
              <th scope="col" className="w-10 px-3 py-3" aria-label="Drill-in" />
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={6} className="text-text-secondary px-4 py-10 text-center text-sm">
                  No customers match the current filters.
                </td>
              </tr>
            ) : (
              visible.map((c) => <PipelineRow key={c.customerId} customer={c} />)
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

interface SortableHeaderProps {
  label: string;
  sortKey: SortKey;
  sort: SortState;
  onSort: (key: SortKey) => void;
}

function SortableHeader({ label, sortKey, sort, onSort }: SortableHeaderProps) {
  const isActive = sort.key === sortKey;
  const ariaSort = isActive ? (sort.direction === "asc" ? "ascending" : "descending") : "none";
  return (
    <th scope="col" aria-sort={ariaSort} className="px-4 py-3">
      <button
        type="button"
        onClick={() => onSort(sortKey)}
        className="flex cursor-pointer items-center gap-1 text-xs font-semibold uppercase tracking-wide text-white hover:opacity-80"
      >
        {label}
        <SortIcon direction={isActive ? sort.direction : null} />
      </button>
    </th>
  );
}

function StaticHeader({ label }: { label: string }) {
  return (
    <th scope="col" className="px-4 py-3 text-xs font-semibold uppercase tracking-wide text-white">
      {label}
    </th>
  );
}

function PipelineRow({ customer }: { customer: PipelineCustomer }) {
  return (
    <tr className="border-border hover:bg-surface-header border-t transition-colors duration-150">
      <td className="px-4 py-3">
        <Link
          to="/onboarding/step-1"
          search={{ customerId: customer.customerId }}
          className="text-text-primary hover:text-primary text-sm font-semibold transition-colors duration-150"
        >
          {customer.name}
        </Link>
      </td>
      <td className="text-text-secondary px-4 py-3 text-sm">{customer.currentStep}</td>
      <td className="px-4 py-3">
        <StatusPill status={customer.status} />
      </td>
      <td className="text-text-secondary px-4 py-3 text-sm">{customer.assignee}</td>
      <td className="text-text-secondary whitespace-nowrap px-4 py-3 text-sm">
        {formatDate(customer.lastActivityAt)}
      </td>
      <td className="px-3 py-3">
        <Link
          to="/onboarding/step-1"
          search={{ customerId: customer.customerId }}
          aria-label={`Open ${customer.name}`}
          className="text-text-secondary hover:text-primary inline-flex h-6 w-6 items-center justify-center"
        >
          <ChevronRightIcon />
        </Link>
      </td>
    </tr>
  );
}

function StatusPill({ status }: { status: PipelineStatus }) {
  // Maps 1:1 to tokens in globals.css (--color-success/warning/error) plus
  // primary-light for "complete" so the tone reads as informational, not alert.
  const styles: Record<PipelineStatus, string> = {
    active: "bg-success-bg text-success-text",
    pending: "bg-warning-bg text-warning-text",
    blocked: "bg-error-bg text-error-text",
    complete: "bg-primary-light text-slate",
  };
  return (
    <span
      className={`rounded-badge inline-flex items-center px-2.5 py-0.5 text-xs font-medium uppercase tracking-wide ${styles[status]}`}
    >
      {STATUS_LABELS[status]}
    </span>
  );
}

interface FilterSelectProps<T extends string> {
  label: string;
  value: T;
  onChange: (value: T) => void;
  options: Array<{ value: T; label: string }>;
}

function FilterSelect<T extends string>({ label, value, onChange, options }: FilterSelectProps<T>) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="text-text-secondary font-medium">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value as T)}
        className="bg-surface border-border rounded-input text-text-primary focus:border-primary cursor-pointer border px-3 py-1.5 text-sm focus:outline-none"
      >
        {options.map((opt) => (
          <option key={opt.value} value={opt.value}>
            {opt.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function SortIcon({ direction }: { direction: SortDirection | null }) {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="12"
      height="12"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={direction === null ? "opacity-40" : "opacity-100"}
    >
      {direction === "asc" ? (
        <polyline points="6 15 12 9 18 15" />
      ) : direction === "desc" ? (
        <polyline points="6 9 12 15 18 9" />
      ) : (
        <>
          <polyline points="6 9 12 3 18 9" />
          <polyline points="6 15 12 21 18 15" />
        </>
      )}
    </svg>
  );
}

function ChevronRightIcon() {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <polyline points="9 18 15 12 9 6" />
    </svg>
  );
}

function compare(a: PipelineCustomer, b: PipelineCustomer, sort: SortState): number {
  const { key, direction } = sort;
  const sign = direction === "asc" ? 1 : -1;
  if (key === "status") {
    // Preserve semantic order rather than alphabetical: blocked > pending > active > complete.
    const rank: Record<PipelineStatus, number> = {
      blocked: 0,
      pending: 1,
      active: 2,
      complete: 3,
    };
    return (rank[a.status] - rank[b.status]) * sign;
  }
  const av = a[key];
  const bv = b[key];
  if (av === bv) return 0;
  return (av > bv ? 1 : -1) * sign;
}

function formatDate(iso: string): string {
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(new Date(iso));
}
