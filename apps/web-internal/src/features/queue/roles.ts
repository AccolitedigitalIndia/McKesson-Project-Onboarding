import type {
  IncomingPractice,
  QueueCase,
  QueueTab,
  RoleQueueResponse,
  StaffRole,
} from "@mckesson/api-types";
import { QUEUE_STAFF_ROLES } from "@mckesson/api-types";
import { money, plural } from "./format";
import type { QueueFilters } from "./search";

// What each role's My Queue shows: its tabs (columns, empty state) and the hero (summary cards,
// "Emerging trend" banner), following Figma "UI – Dashboard" (2237:36071) and the Command Center
// prototype's per-role rules. The BFF decides which cases are in each tab; every hero number is
// counted from those same cases, and every row of a card applies the filter that shows them.

export type QueueRole = Exclude<StaffRole, "portal.admin">;

export type ColumnKey =
  | "practice"
  | "practiceDeclined"
  | "owner"
  | "ownerAct"
  | "onboardingOwner"
  | "priority"
  | "progress"
  | "sla"
  | "age"
  | "blocker"
  | "next"
  | "goLive"
  | "outcome"
  | "closedOn"
  | "value"
  | "stage"
  | "packets"
  | "dataPackage"
  | "issues"
  | "waitingOn";

export interface TabConfig {
  id: QueueTab;
  description?: string;
  columns: ColumnKey[];
  empty: [title: string, body: string];
  /** Others' cases, open to look at only (All Onboarding, Incoming). */
  readOnly?: boolean;
  /** Reached through the filters' "Show: Archived cases", not a tab of its own. */
  archive?: boolean;
  /** Incoming practices, not cases. */
  incoming?: boolean;
  /** Rows to put first (unassigned for the Team Lead, credit declines for Sales). */
  surface?: (c: QueueCase) => boolean;
  /** The time-in-queue filter's title (Figma: "GPO Processing Time"). */
  ageLabel?: string;
  /** What the rows are, for "Showing 1-10 of 24 assigned cases". */
  noun?: string;
}

export interface FilterApply {
  tab?: QueueTab;
  filters?: QueueFilters;
}

/** Status Badge tones (Figma On Track / At Risk / Overdue), plus a plain blue "info". */
export type HeroTone = "overdue" | "at_risk" | "on_track" | "info";

export interface HeroStatusRowModel {
  tone: HeroTone;
  label: string;
  count: number;
  apply?: FilterApply;
}

/** A plain label with its count ("Unassigned 1"): Needs Action, Case Assignment, GPO Queue. */
export interface HeroCountRowModel {
  label: string;
  count: number;
  apply?: FilterApply;
}

export type HeroBody =
  | { kind: "metric"; value: string | number }
  | { kind: "rows"; rows: HeroStatusRowModel[] }
  | { kind: "counts"; rows: HeroCountRowModel[] }
  | {
      kind: "bars";
      rows: { label: string; percent: number; value: string; total: number; apply: FilterApply }[];
    };

export interface HeroCardModel {
  title: string;
  info?: string;
  footer?: string;
  body: HeroBody;
}

export interface HeroModel {
  sub: string;
  cards: HeroCardModel[];
  banner?: { strong: string; text?: string; action?: { label: string; apply: FilterApply } };
}

export interface QueueData {
  response: RoleQueueResponse;
  tab: (id: QueueTab) => QueueCase[];
  incoming: IncomingPractice[];
}

export function queueData(response: RoleQueueResponse): QueueData {
  const byId = new Map(response.cases.map((c) => [c.id, c]));
  return {
    response,
    incoming: response.incoming,
    tab: (id) =>
      (response.tabs.find((t) => t.id === id)?.caseIds ?? [])
        .map((cid) => byId.get(cid))
        .filter((c): c is QueueCase => c !== undefined),
  };
}

// ── shared card builders ──────────────────────────────────────────────────────────────────────

const FUNCTIONS = [
  ["credit", "Credit"],
  ["mdm", "MDM"],
  ["gpo", "GPO"],
  ["tech", "Tech"],
] as const;

function healthCount(list: QueueCase[]) {
  return {
    overdue: list.filter((c) => c.health === "overdue").length,
    atRisk: list.filter((c) => c.health === "at_risk").length,
    onTrack: list.filter((c) => c.health === "on_track").length,
  };
}

const sumValue = (list: QueueCase[]) => list.reduce((s, c) => s + c.estimatedValue, 0);

/**
 * The tab a hero or banner link opens. A link that names no tab filters the tab in view, unless
 * that tab cannot be filtered (the archive, or Incoming, which lists practices and has no
 * filters): then the role's first tab, which is where the hero's counts come from.
 */
export function applyTarget(apply: FilterApply, current: TabConfig, first: TabConfig): QueueTab {
  return apply.tab ?? (current.archive || current.incoming ? first.id : current.id);
}

function withTab(apply: FilterApply, tab?: QueueTab): FilterApply {
  return tab ? { ...apply, tab } : apply;
}

/** Risk Tracker: per function, how many of the cases it holds are at risk or overdue. */
export function functionRows(list: QueueCase[], tab?: QueueTab) {
  return FUNCTIONS.map(([key, label]) => {
    const held = list.filter((c) => c.blocker?.team === key);
    const late = held.filter((c) => c.health !== "on_track").length;
    return {
      label,
      key,
      total: held.length,
      late,
      percent: held.length ? (late / held.length) * 100 : 0,
      value: `${late} of ${held.length}`,
      apply: withTab({ filters: { blocker: [key] } }, tab),
    };
  });
}

export function topBottleneck(list: QueueCase[]) {
  return (
    functionRows(list)
      .filter((r) => r.late > 0)
      .sort((a, b) => b.late - a.late || b.total - a.total)[0] ?? null
  );
}

/** "Emerging trend: Credit delays tied to 4 of 7 at risk cases." */
function trendBanner(list: QueueCase[], tab?: QueueTab): HeroModel["banner"] {
  const top = topBottleneck(list);
  const late = list.filter((c) => c.health !== "on_track").length;
  return top
    ? {
        strong: "Emerging trend:",
        text: `${top.label} delays tied to ${top.late} of ${late} at risk cases.`,
        action: { label: "View Accounts", apply: withTab(top.apply, tab) },
      }
    : { strong: "No emerging trend.", text: "Every function is on pace." };
}

/** "Credit is the top bottleneck for the team. 3 of 6 cases held by Credit are at risk." */
function bottleneckBanner(list: QueueCase[]): HeroModel["banner"] {
  const top = topBottleneck(list);
  return top
    ? {
        strong: `${top.label} is the top bottleneck for the team.`,
        text: `${top.late} of ${plural(top.total, "case", "cases")} held by ${top.label} ${top.late === 1 ? "is" : "are"} at risk.`,
        action: { label: "View Cases", apply: top.apply },
      }
    : { strong: "No bottleneck right now.", text: "Every function is on pace." };
}

/** Case Breakdown. The onboarding roles see Overdue, At Risk and On Track with "N cases total".
 * The other roles (`lateOnly`) see only what needs them: Overdue and At Risk, the ones that
 * have any, and the total counts those. */
function breakdownCard(
  list: QueueCase[],
  options: { tab?: QueueTab; lateOnly?: boolean; total?: string } = {},
): HeroCardModel {
  const { tab, lateOnly = false } = options;
  const s = healthCount(list);
  const rows: HeroStatusRowModel[] = [
    {
      tone: "overdue",
      label: "Overdue",
      count: s.overdue,
      apply: withTab({ filters: { health: ["overdue"] } }, tab),
    },
    {
      tone: "at_risk",
      label: "At Risk",
      count: s.atRisk,
      apply: withTab({ filters: { health: ["at_risk"] } }, tab),
    },
    {
      tone: "on_track",
      label: "On Track",
      count: s.onTrack,
      apply: withTab({ filters: { health: ["on_track"] } }, tab),
    },
  ];
  const shown = lateOnly ? rows.filter((r) => r.tone !== "on_track" && r.count > 0) : rows;
  const total = lateOnly ? s.overdue + s.atRisk : list.length;
  return {
    title: "Case Breakdown",
    body: { kind: "rows", rows: shown },
    footer: options.total ?? `${plural(total, "case", "cases")} total`,
  };
}

function riskTrackerCard(list: QueueCase[], footer: string, tab?: QueueTab): HeroCardModel {
  return {
    title: "Risk Tracker",
    info: "Where cases are waiting right now, by function, and how many of those are at risk or overdue.",
    body: { kind: "bars", rows: functionRows(list, tab) },
    footer,
  };
}

function valueCard(list: QueueCase[], title: string, footer: string): HeroCardModel {
  return {
    title,
    info: "Estimated annual spend of the cases counted here.",
    body: { kind: "metric", value: money(sumValue(list)) },
    footer,
  };
}

/** A card of counts by stage: `stages` pairs the stage's key in the data (also the Status
 * filter's value) with the label shown. Stages with no cases are left out. */
function stageCard(
  title: string,
  info: string,
  list: QueueCase[],
  stages: [stage: string, label: string][],
): HeroCardModel {
  const count = (o: string) => list.filter((c) => c.stage?.key === o).length;
  return {
    title,
    info,
    body: {
      kind: "counts",
      rows: stages
        .filter(([stage]) => count(stage) > 0)
        .map(([stage, label]) => ({
          label,
          count: count(stage),
          apply: { filters: { status: [stage] } },
        })),
    },
    footer: needAttention(list.length),
  };
}

const needAttention = (n: number) => `${plural(n, "case needs", "cases need")} attention`;

const needLine = (n: number) => (n ? ` ${n} require immediate attention.` : "");
const needToday = (n: number) => (n ? ` ${plural(n, "needs", "need")} attention today.` : "");

// ── per role ──────────────────────────────────────────────────────────────────────────────────

export const ROLE_CONFIG: Record<
  QueueRole,
  { tabs: TabConfig[]; hero: (d: QueueData) => HeroModel }
> = {
  "onboarding.specialist": {
    tabs: [
      {
        id: "my_queue",
        noun: "assigned cases",
        columns: ["practice", "priority", "progress", "sla", "age", "blocker", "next", "goLive"],
        empty: [
          "Your queue is empty",
          "Cases assigned to you appear here once a release from Sales moves them into customer intake.",
        ],
      },
      {
        id: "all_onboarding",
        readOnly: true,
        description:
          "Every active onboarding across the team, including other specialists' queues. Open any row for details.",
        columns: ["practice", "owner", "priority", "progress", "sla", "age", "blocker", "goLive"],
        empty: [
          "No active onboardings",
          "Active onboardings for the whole team appear here so you can see what others are working on. This tab is read-only.",
        ],
      },
      {
        id: "archived",
        archive: true,
        noun: "archived cases",
        description: "Completed and declined accounts.",
        columns: ["practice", "outcome", "closedOn", "value"],
        empty: [
          "No archived accounts",
          "Completed and declined accounts move here so they stay reachable without cluttering your queue.",
        ],
      },
    ],
    hero: (d) => {
      const q = d.tab("my_queue");
      const s = healthCount(q);
      return {
        sub: `You have ${plural(q.length, "open case", "open cases")}.${needLine(s.overdue + s.atRisk)}`,
        cards: [
          {
            title: "My Queue",
            body: { kind: "metric", value: q.length },
            footer: "Cases have been assigned to you.",
          },
          breakdownCard(q),
          riskTrackerCard(q, "Assigned to me"),
          valueCard(q, "My Pipeline Value", "Potential revenue in my queue"),
        ],
        banner: trendBanner(q),
      };
    },
  },

  "onboarding.team_lead": {
    tabs: [
      {
        id: "team_overview",
        noun: "team cases",
        surface: (c) => !c.owner,
        columns: [
          "practice",
          "ownerAct",
          "priority",
          "progress",
          "sla",
          "age",
          "blocker",
          "goLive",
        ],
        empty: ["No open team cases", "Open cases for everyone on your team appear here."],
      },
      {
        id: "incoming",
        readOnly: true,
        incoming: true,
        noun: "practices",
        description:
          "Practices that have been created but have not reached a specialist's queue yet. Read-only.",
        columns: [],
        empty: [
          "Nothing incoming yet",
          "Larger practices that have been created but have not reached a specialist yet appear here for early visibility. This tab is read-only.",
        ],
      },
    ],
    hero: (d) => {
      const q = d.tab("team_overview");
      const unassigned = (c: QueueCase) => !c.owner && !c.reassigned;
      const un = q.filter(unassigned).length;
      const re = q.filter((c) => c.reassigned).length;
      const bl = q.filter((c) => c.stalled).length;
      // A case can be both reassigned and blocked: count each case once.
      const need = q.filter((c) => unassigned(c) || c.reassigned || c.stalled).length;
      const late = q.filter((c) => c.health !== "on_track");
      return {
        sub: `Your team has ${plural(q.length, "open case", "open cases")}.${needLine(need)}`,
        cards: [
          {
            title: "Open Team Cases",
            body: { kind: "metric", value: q.length },
            footer: `Total revenue impact: ${money(sumValue(late))}`,
          },
          {
            title: "Case Assignment",
            info: "Cases with no owner, cases reassigned to you because their owner left the group, and cases that are blocked. Only you can assign owners.",
            body: {
              kind: "counts",
              rows: [
                { label: "Unassigned", count: un, apply: { filters: { flag: "unassigned" } } },
                { label: "Reassigned", count: re, apply: { filters: { flag: "reassigned" } } },
                { label: "Blocked", count: bl, apply: { filters: { flag: "blocked" } } },
              ],
            },
            footer: needAttention(need),
          },
          breakdownCard(q, { total: `${plural(q.length, "open case", "open cases")} total` }),
          valueCard(q, "Team Pipeline Value", "Potential revenue in queue"),
        ],
        banner: bottleneckBanner(q),
      };
    },
  },

  "credit.specialist": {
    tabs: [
      {
        id: "credit_queue",
        noun: "credit-ready cases",
        ageLabel: "Credit Processing Time",
        columns: ["practice", "priority", "progress", "sla", "age", "goLive", "next"],
        empty: [
          "No cases ready for credit review",
          "Cases appear here when credit information and documents are complete.",
        ],
      },
    ],
    hero: (d) => {
      const q = d.tab("credit_queue");
      const s = healthCount(q);
      return {
        sub: `${plural(q.length, "credit-ready case is", "credit-ready cases are")} in your queue.${needToday(s.overdue + s.atRisk)}`,
        cards: [
          stageCard(
            "Needs Action",
            "New: credit information and documents are complete and nobody has started. In-process: under review. Follow up: you asked Onboarding for more information.",
            q,
            [
              ["new", "New"],
              ["in_process", "In-process"],
              ["follow_up", "Follow up"],
            ],
          ),
          breakdownCard(q, { lateOnly: true }),
          valueCard(q, "Estimated Spend", "Based on source documents"),
          {
            title: "Declines This Month",
            info: "Cases you declined in the last 30 days. Sales is notified of each one.",
            body: { kind: "metric", value: d.response.declinedRecently },
            footer: "View case details for more information",
          },
        ],
      };
    },
  },

  "gpo.specialist": {
    tabs: [
      {
        id: "gpo_queue",
        noun: "GPO cases",
        ageLabel: "GPO Processing Time",
        columns: [
          "practice",
          "priority",
          "stage",
          "packets",
          "progress",
          "sla",
          "age",
          "blocker",
          "goLive",
          "next",
        ],
        empty: [
          "No GPO cases yet",
          "Cases appear here once the minimum enrollment data has been provided.",
        ],
      },
    ],
    hero: (d) => {
      const q = d.tab("gpo_queue");
      const s = healthCount(q);
      const pending = (c: QueueCase) => c.packets.filter((p) => p.status !== "completed").length;
      const total = q.reduce((n, c) => n + pending(c), 0);
      return {
        sub: `${plural(q.length, "case has", "cases have")} minimum enrollment data and ${q.length === 1 ? "is" : "are"} in your queue.${needToday(s.overdue + s.atRisk)}`,
        cards: [
          stageCard(
            "GPO Queue",
            "Cases with the minimum enrollment data, by where enrollment stands. Onboarding means you asked Onboarding for more information.",
            q,
            [
              ["not_started", "New"],
              ["in_progress", "In-process"],
              ["submitted", "Submitted"],
              ["rfi", "Onboarding"],
            ],
          ),
          breakdownCard(q, { lateOnly: true }),
          valueCard(q, "Estimated Spend", "Estimated spend on open cases"),
          {
            title: "Manufacturer Packets",
            info: "Manufacturer packets not yet marked complete, across all your cases.",
            body: { kind: "metric", value: total },
            footer: `Pending across ${plural(q.filter((c) => pending(c) > 0).length, "case", "cases")}`,
          },
        ],
      };
    },
  },

  "bd.sales_ae": {
    tabs: [
      {
        id: "start_onboarding",
        noun: "cases ready to start",
        description:
          "Onboarding has not started. Validate the information on each case, then start onboarding: the case moves to Active and the customer is sent their invitation.",
        // No Progress or Status here: there is nothing to measure until onboarding starts.
        columns: ["practice", "priority", "issues", "age", "goLive", "next"],
        empty: [
          "Nothing to start right now",
          "Cases appear here once their data enrichment has finished and they are ready for you to validate.",
        ],
      },
      {
        id: "pending",
        noun: "active cases",
        description:
          "Everything else in your pipeline: still moving through other teams, waiting on someone, or declined by Credit.",
        surface: (c) => c.status === "declined",
        columns: [
          "practiceDeclined",
          "priority",
          "waitingOn",
          "progress",
          "sla",
          "age",
          "goLive",
          "next",
        ],
        empty: [
          "Nothing active",
          "Cases that are not ready for you yet appear here with their current step and who has the next action. Credit declines come first.",
        ],
      },
    ],
    hero: (d) => {
      const start = d.tab("start_onboarding");
      const pendingAll = d.tab("pending");
      const all = [...start, ...pendingAll];
      const dec = pendingAll.filter((c) => c.status === "declined").length;
      const bl = all.filter((c) => c.stalled).length;
      return {
        sub: `${plural(start.length, "case is", "cases are")} ready for your review.${dec ? ` ${plural(dec, "credit decline needs", "credit declines need")} attention.` : ""}`,
        cards: [
          {
            title: "Needs Action",
            info: "Ready for Review: enrichment has finished, and nothing reaches the customer until you release it. Declined Credit: Sales has been notified of each one. Blocked: the case has stopped moving.",
            body: {
              kind: "counts",
              rows: [
                {
                  label: "Ready for Review",
                  count: start.length,
                  apply: { tab: "start_onboarding", filters: {} },
                },
                {
                  label: "Declined Credit",
                  count: dec,
                  apply: { tab: "pending", filters: { status: ["declined"] } },
                },
                {
                  label: "Blocked",
                  count: bl,
                  apply: { tab: "pending", filters: { flag: "blocked" } },
                },
              ],
            },
            footer: needAttention(start.length + dec + bl),
          },
          // Counted over the whole Active tab (id "pending"), so each number matches its rows.
          breakdownCard(pendingAll, { tab: "pending", lateOnly: true }),
          riskTrackerCard(pendingAll, "Assigned to me", "pending"),
          valueCard(
            all.filter((c) => c.status !== "declined"),
            "My Pipeline Value",
            "Across all accounts",
          ),
        ],
      };
    },
  },

  "mdm.specialist": {
    tabs: [
      {
        id: "mdm_queue",
        noun: "handoffs",
        ageLabel: "MDM Processing Time",
        columns: [
          "practice",
          "onboardingOwner",
          "priority",
          "stage",
          "dataPackage",
          "progress",
          "sla",
          "age",
          "goLive",
          "next",
        ],
        empty: [
          "No handoffs yet",
          "Cases appear here when account setup is complete and Onboarding sends them to MDM.",
        ],
      },
    ],
    hero: (d) => {
      const q = d.tab("mdm_queue");
      const open = q.filter((c) => c.stage?.key !== "complete");
      const s = healthCount(open);
      return {
        sub: `${plural(open.length, "open handoff", "open handoffs")}.${needToday(s.overdue + s.atRisk)}`,
        cards: [
          stageCard(
            "Needs Action",
            "Customers whose account setup is finished and whose data package has been sent to MDM, by where the handoff stands.",
            open,
            [
              ["in_progress", "In-process"],
              ["rfi", "Waiting on Onboarding"],
              ["returned", "Returned to Onboarding"],
            ],
          ),
          breakdownCard(open, { lateOnly: true }),
          valueCard(open, "Estimated Spend", "Estimated spend on open cases"),
          {
            title: "Waiting on Onboarding",
            info: "Handoffs you sent back or asked Onboarding about. They return to you when Onboarding replies.",
            body: {
              kind: "metric",
              value: open.filter((c) => c.stage?.key === "rfi" || c.stage?.key === "returned")
                .length,
            },
            footer: "Cases paused until Onboarding replies",
          },
        ],
      };
    },
  },
};

/** Every role with a dashboard, in dashboard order. */
export const QUEUE_ROLES = QUEUE_STAFF_ROLES.filter(
  (role): role is QueueRole => role !== "portal.admin",
);

export function isQueueRole(role: StaffRole | null | undefined): role is QueueRole {
  return !!role && role !== "portal.admin";
}

export function tabConfig(role: QueueRole, id: QueueTab | undefined): TabConfig {
  const tabs = ROLE_CONFIG[role].tabs;
  return tabs.find((t) => t.id === id) ?? tabs[0]!;
}
