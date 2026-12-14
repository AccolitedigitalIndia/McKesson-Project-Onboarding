import {
  CaseHealthEnum,
  CasePriorityEnum,
  QueueTabEnum,
  type CaseHealth,
  type CasePriority,
  type QueueTab,
} from "@mckesson/api-types";

// The dashboard's state lives in the URL (/internal/dashboard/<role>?tab=…&health=at_risk), so a
// filtered view can be shared, survives a reload, and Back undoes a hero-card click.

export type QueueView = "list" | "cards";
export type SortDirection = "asc" | "desc";
export type AgeBucket = "lt3" | "3to7" | "gt7";
export type WaitingFilter = "customer" | "mckesson";
export type QueueFlag =
  | "unassigned"
  | "open_issues"
  | "overdue_issues"
  | "blocked"
  | "reassigned"
  | "waiting_customer";

/** Each filter is a list of chosen values (any of them matches); `flag` comes from the hero. */
export interface QueueFilters {
  status?: string[];
  owner?: string[];
  age?: AgeBucket[];
  health?: CaseHealth[];
  blocker?: string[];
  waiting?: WaitingFilter[];
  priority?: CasePriority[];
  customer?: string[];
  flag?: QueueFlag;
}

export type ListFilterKey = Exclude<keyof QueueFilters, "flag">;

export const FILTER_KEYS = [
  "status",
  "owner",
  "age",
  "health",
  "blocker",
  "waiting",
  "priority",
  "customer",
  "flag",
] as const satisfies readonly (keyof QueueFilters)[];

export interface QueueSearch extends QueueFilters {
  tab?: QueueTab;
  view?: QueueView;
  q?: string;
  sort?: string;
  dir?: SortDirection;
}

const AGES: readonly AgeBucket[] = ["lt3", "3to7", "gt7"];
const FLAGS: readonly QueueFlag[] = [
  "unassigned",
  "open_issues",
  "overdue_issues",
  "blocked",
  "reassigned",
  "waiting_customer",
];

function str(v: unknown, max = 120): string | undefined {
  // The router JSON-parses search values, so an id or a name made of digits arrives as a number.
  const text = typeof v === "number" && Number.isFinite(v) ? String(v) : v;
  return typeof text === "string" && text.trim() && text.length <= max ? text : undefined;
}

function oneOf<T extends string>(v: unknown, options: readonly T[]): T | undefined {
  return typeof v === "string" && (options as readonly string[]).includes(v) ? (v as T) : undefined;
}

function list(v: unknown, keep: (x: unknown) => string | undefined): string[] | undefined {
  const items = (Array.isArray(v) ? v : v === undefined ? [] : [v])
    .slice(0, 50)
    .map(keep)
    .filter((x): x is string => x !== undefined);
  return items.length ? [...new Set(items)] : undefined;
}

const oneOfList = <T extends string>(v: unknown, options: readonly T[]) =>
  list(v, (x) => oneOf(x, options)) as T[] | undefined;

/** Every column a queue or the Incoming list can be sorted by. A `sort` from the URL that is
 * not one of these is dropped: the sorters look the key up, so an unknown one (or `__proto__`)
 * must never reach them. */
export const SORT_KEYS = [
  "practice",
  "priority",
  "progress",
  "sla",
  "age",
  "blocker",
  "goLive",
  "next",
  "owner",
  "outcome",
  "closedOn",
  "value",
  "stage",
  "packets",
  "issues",
  "waitingOn",
  "size",
  "arrival",
  "rep",
] as const;

/** Anything unknown in the URL is dropped, never trusted. */
export function parseQueueSearch(raw: Record<string, unknown>): QueueSearch {
  const out: QueueSearch = {
    tab: oneOf(raw.tab, QueueTabEnum.options),
    view: oneOf(raw.view, ["list", "cards"] as const),
    q: str(raw.q),
    sort: oneOf(raw.sort, SORT_KEYS),
    dir: oneOf(raw.dir, ["asc", "desc"] as const),
    status: list(raw.status, (x) => str(x)),
    owner: list(raw.owner, (x) => str(x)),
    age: oneOfList(raw.age, AGES),
    health: oneOfList(raw.health, CaseHealthEnum.options),
    blocker: list(raw.blocker, (x) => str(x, 40)),
    waiting: oneOfList(raw.waiting, ["customer", "mckesson"] as const),
    priority: oneOfList(raw.priority, CasePriorityEnum.options),
    customer: list(raw.customer, (x) => str(x)),
    flag: oneOf(raw.flag, FLAGS),
  };
  return Object.fromEntries(Object.entries(out).filter(([, v]) => v !== undefined)) as QueueSearch;
}

export function activeFilters(search: QueueFilters): (keyof QueueFilters)[] {
  return FILTER_KEYS.filter((k) => {
    const v = search[k];
    return Array.isArray(v) ? v.length > 0 : v !== undefined;
  });
}

/** How many choices are made in all (the "Filter By (n)" count). */
export function filterCount(search: QueueFilters): number {
  return FILTER_KEYS.reduce((n, k) => {
    const v = search[k];
    return n + (Array.isArray(v) ? v.length : v ? 1 : 0);
  }, 0);
}

export function withoutFilters<T extends QueueSearch>(search: T): QueueSearch {
  const next: QueueSearch = { ...search };
  for (const k of FILTER_KEYS) delete next[k];
  return next;
}
