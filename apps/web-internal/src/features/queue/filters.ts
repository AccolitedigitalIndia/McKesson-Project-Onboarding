import {
  CASE_HEALTH_LABELS,
  CASE_OUTCOME_LABELS,
  CASE_PRIORITY_LABELS,
  CASE_STATUS_LABELS,
  WORK_FUNCTION_LABELS,
  type QueueCase,
  type WorkFunction,
} from "@mckesson/api-types";
import { COLUMNS, FILTERS } from "../../content/queueCopy";
import type { AgeBucket, ListFilterKey, QueueFilters, QueueFlag, SortDirection } from "./search";

// Filtering, search and sorting for the queue. Pure functions over the cases the BFF sent, so
// the hero counts and the rows they lead to always agree.
//
// A filter's value is always a key or an id (a stage key, a status, an owner's id, a case id),
// never the text shown: two people with one name stay two owners, and rewording a label changes
// no filter, no hero count and no shared link. The text comes from `filterNames`.

export interface StatusContext {
  /** Credit, GPO and MDM filter by their own stage ("In process"), others by case status. */
  usesStage: boolean;
  /** The Archived tab filters by outcome. */
  archive: boolean;
}

/** The status shown for a case. */
export function statusOf(c: QueueCase, ctx: StatusContext): string {
  if (ctx.usesStage && c.stage) return c.stage.label;
  if (ctx.archive && c.outcome) return CASE_OUTCOME_LABELS[c.outcome];
  return CASE_STATUS_LABELS[c.status];
}

/** The Status filter's value for a case: its stage key, its outcome or its status. */
export function statusKey(c: QueueCase, ctx: StatusContext): string {
  if (ctx.usesStage && c.stage) return c.stage.key;
  if (ctx.archive && c.outcome) return c.outcome;
  return c.status;
}

export const ownerName = (c: QueueCase) => c.owner?.name ?? COLUMNS.unassigned;

/** The Owner filter's value for a case with no owner. */
export const NO_OWNER = "unassigned";

/** The Owner filter's value for a case: the owner's id. */
export const ownerKey = (c: QueueCase) => c.owner?.id ?? NO_OWNER;

/** The text of the filter values that are ids or keys, read from the cases they came from. */
export interface FilterNames {
  status: Record<string, string>;
  owner: Record<string, string>;
  customer: Record<string, string>;
}

export function filterNames(cases: QueueCase[], ctx: StatusContext): FilterNames {
  const names: FilterNames = { status: {}, owner: {}, customer: {} };
  for (const c of cases) {
    names.status[statusKey(c, ctx)] = statusOf(c, ctx);
    names.owner[ownerKey(c)] = ownerName(c);
    names.customer[c.id] = c.practice;
  }
  return names;
}

export function ageOf(days: number): AgeBucket {
  return days < 3 ? "lt3" : days <= 7 ? "3to7" : "gt7";
}

/** The blocker filter's key: the blocking team, "stalled" (no recent progress) or "none". */
export function blockerKey(c: QueueCase): string {
  return c.blocker?.team ?? (c.stalled ? "stalled" : "none");
}

export function blockerText(c: QueueCase): string | null {
  return c.blocker?.text ?? (c.stalled ? FILTERS.stalled : null);
}

export function blockerLabel(key: string): string {
  if (key === "stalled") return FILTERS.stalled;
  if (key === "none") return FILTERS.notBlocked;
  return FILTERS.blockedBy(WORK_FUNCTION_LABELS[key as WorkFunction] ?? key);
}

export const isUnassigned = (c: QueueCase) => !c.owner;

export const FLAG_TESTS: Record<QueueFlag, (c: QueueCase) => boolean> = {
  unassigned: (c) => isUnassigned(c) && !c.reassigned,
  open_issues: (c) => c.openIssueCount > 0,
  overdue_issues: (c) => c.overdueIssue,
  blocked: (c) => c.stalled,
  reassigned: (c) => c.reassigned,
  waiting_customer: (c) => c.waitingOn.party === "customer",
};

/** Within one filter any chosen value matches; across filters all must. */
const any = <T>(chosen: readonly T[] | undefined, value: T) =>
  !chosen?.length || chosen.includes(value);

export function matches(c: QueueCase, f: QueueFilters, ctx: StatusContext): boolean {
  return (
    any(f.status, statusKey(c, ctx)) &&
    any(f.owner, ownerKey(c)) &&
    any(f.age, ageOf(c.daysInQueue)) &&
    any(f.health, c.health) &&
    any<string>(f.blocker, blockerKey(c)) &&
    any<string>(f.waiting, c.waitingOn.party) &&
    any(f.priority, c.priority) &&
    any(f.customer, c.id) &&
    (!f.flag || FLAG_TESTS[f.flag](c))
  );
}

export function applyFilters(cases: QueueCase[], f: QueueFilters, ctx: StatusContext) {
  return cases.filter((c) => matches(c, f, ctx));
}

export function searchCases<T extends { practice: string; caseNumber?: string }>(
  cases: T[],
  q: string | undefined,
): T[] {
  const term = q?.trim().toLowerCase();
  if (!term) return cases;
  return cases.filter(
    (c) =>
      c.practice.toLowerCase().includes(term) || (c.caseNumber ?? "").toLowerCase().includes(term),
  );
}

// ── sorting ───────────────────────────────────────────────────────────────────────────────────

const HEALTH_RANK = { overdue: 0, at_risk: 1, on_track: 2 } as const;

const packetsPending = (c: QueueCase) => c.packets.filter((p) => p.status !== "completed").length;

/** The go-live date as a sort key: a case with no date yet sorts after every dated one. */
function goLiveKey(c: QueueCase): string {
  return c.goLiveDate ?? "￿";
}

/** Sort keys per column. Priority sorts by value, largest first. */
export const SORT_VALUE: Record<string, (c: QueueCase) => string | number> = {
  practice: (c) => c.practice.toLowerCase(),
  priority: (c) => -c.estimatedValue,
  progress: (c) => c.progress,
  sla: (c) => HEALTH_RANK[c.health],
  age: (c) => -c.daysInQueue,
  blocker: (c) => blockerText(c) ?? "￿",
  goLive: goLiveKey,
  next: (c) => c.nextAction.label,
  owner: (c) => ownerName(c),
  outcome: (c) => (c.outcome ? CASE_OUTCOME_LABELS[c.outcome] : ""),
  closedOn: (c) => c.closedOn ?? "",
  value: (c) => -c.estimatedValue,
  stage: (c) => c.stage?.key ?? "",
  packets: packetsPending,
  issues: (c) => c.releaseIssueCount,
  waitingOn: (c) => c.waitingOn.label,
};

export function sortCases(
  cases: QueueCase[],
  key?: string,
  dir: SortDirection = "asc",
): QueueCase[] {
  // Own keys only: a key such as "__proto__" would otherwise find an inherited non-function.
  const value =
    (key && Object.hasOwn(SORT_VALUE, key) ? SORT_VALUE[key] : null) ?? SORT_VALUE.priority!;
  const sign = dir === "desc" ? -1 : 1;
  return [...cases].sort((a, b) => {
    // A case with no go-live date is last in both directions, not first when descending.
    if (key === "goLive" && (!a.goLiveDate || !b.goLiveDate)) {
      if (!a.goLiveDate && !b.goLiveDate) return 0;
      return a.goLiveDate ? -1 : 1;
    }
    const x = value(a);
    const y = value(b);
    const order = x > y ? 1 : x < y ? -1 : 0;
    return order * sign || goLiveKey(a).localeCompare(goLiveKey(b));
  });
}

/** Rows that need the role's attention first (unassigned, credit declines), keeping order. */
export function surfaceFirst(cases: QueueCase[], surface?: (c: QueueCase) => boolean) {
  if (!surface) return cases;
  return [...cases.filter(surface), ...cases.filter((c) => !surface(c))];
}

// ── filter drawer groups ──────────────────────────────────────────────────────────────────────

export interface FilterGroup {
  key: ListFilterKey;
  legend: string;
  allLabel: string;
  options: { value: string; label: string }[];
}

const uniq = <T>(values: T[]) => [...new Set(values)];

export function filterGroups(
  base: QueueCase[],
  ctx: StatusContext & { hasOwner: boolean; hasBlocker: boolean; ageLabel: string },
): FilterGroup[] {
  const groups: FilterGroup[] = [];
  const names = filterNames(base, ctx);
  const named = (of: Record<string, string>, keys: string[]) =>
    keys.map((value) => ({ value, label: of[value] ?? value }));
  groups.push({
    key: "status",
    legend: FILTERS.status,
    allLabel: FILTERS.allStatuses,
    options: named(names.status, uniq(base.map((c) => statusKey(c, ctx)))),
  });
  if (ctx.hasOwner) {
    const owners = uniq(base.map(ownerKey));
    if (owners.length > 1)
      groups.push({
        key: "owner",
        legend: FILTERS.owner,
        allLabel: FILTERS.allOwners,
        options: named(names.owner, owners),
      });
  }
  if (!ctx.archive) {
    groups.push({
      key: "age",
      legend: ctx.ageLabel,
      allLabel: FILTERS.anyAge,
      options: Object.entries(FILTERS.ageBuckets).map(([value, label]) => ({ value, label })),
    });
    groups.push({
      key: "health",
      legend: FILTERS.health,
      allLabel: FILTERS.anyHealth,
      options: (["on_track", "at_risk", "overdue"] as const).map((h) => ({
        value: h,
        label: CASE_HEALTH_LABELS[h],
      })),
    });
    if (ctx.hasBlocker)
      groups.push({
        key: "blocker",
        legend: FILTERS.blocker,
        allLabel: FILTERS.anyBlocker,
        options: uniq(base.map(blockerKey)).map((k) => ({ value: k, label: blockerLabel(k) })),
      });
    groups.push({
      key: "waiting",
      legend: FILTERS.waiting,
      allLabel: FILTERS.anyWaiting,
      options: [
        { value: "customer", label: FILTERS.waitingCustomer },
        { value: "mckesson", label: FILTERS.waitingMckesson },
      ],
    });
    groups.push({
      key: "priority",
      legend: FILTERS.priority,
      allLabel: FILTERS.anyPriority,
      options: (["standard", "high"] as const).map((p) => ({
        value: p,
        label: CASE_PRIORITY_LABELS[p],
      })),
    });
  }
  groups.push({
    key: "customer",
    legend: FILTERS.customer,
    allLabel: FILTERS.allCustomers,
    options: [...base]
      .sort((a, b) => a.practice.localeCompare(b.practice))
      .map((c) => ({ value: c.id, label: c.practice })),
  });
  return groups;
}

/** The label of an applied filter, for its chip. `names` gives the text of a status, owner or
 * customer value; without it (a value no case on screen has) the value itself is shown. */
export function chipLabel(
  key: keyof QueueFilters,
  value: string,
  ageLabel: string,
  names?: FilterNames,
): string {
  switch (key) {
    case "status":
      return `${FILTERS.status}: ${names?.status[value] ?? value}`;
    case "owner":
      return `${FILTERS.owner}: ${names?.owner[value] ?? value}`;
    case "age":
      return `${ageLabel}: ${FILTERS.ageBuckets[value as AgeBucket] ?? value}`;
    case "health":
      return `${FILTERS.health}: ${CASE_HEALTH_LABELS[value as keyof typeof CASE_HEALTH_LABELS] ?? value}`;
    case "blocker":
      return blockerLabel(value);
    case "waiting":
      return `${FILTERS.waiting}: ${value === "customer" ? FILTERS.waitingCustomer : FILTERS.waitingMckesson}`;
    case "priority":
      return `${FILTERS.priority}: ${CASE_PRIORITY_LABELS[value as keyof typeof CASE_PRIORITY_LABELS] ?? value}`;
    case "customer":
      return `${FILTERS.customer}: ${names?.customer[value] ?? value}`;
    case "flag":
      return FILTERS.flags[value as QueueFlag] ?? value;
  }
}
