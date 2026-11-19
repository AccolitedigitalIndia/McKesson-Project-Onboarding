import {
  PRIORITIES,
  SLA_STATUSES,
  type Account,
  type SlaStatus,
  type Team,
} from "./mockDashboardData";

export type SortKey = "practice" | "priority" | "progress" | "sla" | "blocker" | "goLive";
export type SortDirection = "asc" | "desc";

export interface SortState {
  key: SortKey;
  direction: SortDirection;
}

export interface AccountFilters {
  sla: SlaStatus | null;
  team: Team | null;
  query: string;
}

export const EMPTY_FILTERS: AccountFilters = { sla: null, team: null, query: "" };

export const PAGE_SIZE = 6;

// Most urgent first when sorting by SLA: overdue > at risk > on track.
const SLA_RANK: Record<SlaStatus, number> = { overdue: 0, at_risk: 1, on_track: 2 };

export function hasActiveFilter(filters: AccountFilters): boolean {
  return filters.sla !== null || filters.team !== null || filters.query.trim() !== "";
}

export function filterAccounts(accounts: Account[], filters: AccountFilters): Account[] {
  const query = filters.query.trim().toLowerCase();
  return accounts.filter((a) => {
    if (filters.sla && a.sla !== filters.sla) return false;
    if (filters.team && a.blockerTeam !== filters.team) return false;
    if (query && !a.practice.toLowerCase().includes(query)) return false;
    return true;
  });
}

function compare(a: Account, b: Account, key: SortKey): number {
  switch (key) {
    case "practice":
      return a.practice.localeCompare(b.practice);
    case "priority":
      // Critical first when ascending.
      return PRIORITIES.indexOf(b.priority) - PRIORITIES.indexOf(a.priority);
    case "progress":
      return a.progress - b.progress;
    case "sla":
      return SLA_RANK[a.sla] - SLA_RANK[b.sla];
    case "blocker":
      // Accounts with no blocker sort last.
      return (a.blocker ?? "￿").localeCompare(b.blocker ?? "￿");
    case "goLive":
      return a.goLive.localeCompare(b.goLive);
  }
}

export function sortAccounts(accounts: Account[], sort: SortState | null): Account[] {
  if (!sort) return accounts;
  const sign = sort.direction === "asc" ? 1 : -1;
  return [...accounts].sort((a, b) => compare(a, b, sort.key) * sign);
}

export function nextSort(current: SortState | null, key: SortKey): SortState | null {
  if (!current || current.key !== key) return { key, direction: "asc" };
  if (current.direction === "asc") return { key, direction: "desc" };
  return null;
}

export function countBySla(accounts: Account[]): Record<SlaStatus, number> {
  const counts = Object.fromEntries(SLA_STATUSES.map((s) => [s, 0])) as Record<SlaStatus, number>;
  for (const a of accounts) counts[a.sla] += 1;
  return counts;
}

const dateFormat = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});

export function formatGoLive(iso: string): string {
  return dateFormat.format(new Date(`${iso}T00:00:00Z`));
}

const shortDateFormat = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

export function formatGoLiveShort(iso: string): string {
  return shortDateFormat.format(new Date(`${iso}T00:00:00Z`));
}
