import type { QueueCase, QueueTab, RoleQueueResponse } from "@mckesson/api-types";
import { describe, expect, it } from "vitest";
import {
  applyFilters,
  blockerKey,
  chipLabel,
  filterGroups,
  filterNames,
  NO_OWNER,
  SORT_VALUE,
  sortCases,
  statusOf,
  surfaceFirst,
} from "../filters";
import { FILTERS } from "../../../content/queueCopy";
import { money } from "../format";
import {
  applyTarget,
  queueData,
  ROLE_CONFIG,
  tabConfig,
  type HeroBody,
  type QueueRole,
} from "../roles";
import { INCOMING_SORT, sortIncoming } from "../columns";
import { parseQueueSearch, SORT_KEYS } from "../search";

function qc(id: string, over: Partial<QueueCase> = {}): QueueCase {
  return {
    id,
    caseNumber: `OB-${id}`,
    practice: `Practice ${id}`,
    specialty: "Cardiology",
    priority: "standard",
    estimatedValue: 1_000_000,
    owner: { id: "stf-sam", name: "Sam Specialist" },
    ownerIsMe: true,
    reassigned: false,
    salesRep: "Max Manager",
    status: "in_progress",
    health: "on_track",
    slaPaused: false,
    goLiveDate: "2027-01-15",
    daysInQueue: 2,
    progress: 50,
    functionProgress: [],
    blocker: null,
    stalled: false,
    openIssueCount: 0,
    overdueIssue: false,
    otherIssues: [],
    waitingOn: { party: "mckesson", team: "onboarding", label: "Onboarding" },
    nextAction: { label: "Continue onboarding", ownerLabel: "You", mine: true },
    stage: null,
    packets: [],
    releaseIssueCount: 0,
    dataPackage: null,
    outcome: null,
    closedOn: null,
    actions: [],
    assigneeIds: [],
    ...over,
  };
}

// A spread of cases that touches every hero row: health, blockers, owners, stages, declines.
const CASES: QueueCase[] = [
  qc("a", {
    health: "overdue",
    blocker: { team: "gpo", text: "GPO conflict" },
    estimatedValue: 4.2e6,
  }),
  qc("b", { health: "at_risk", blocker: { team: "credit", text: "Awaiting decision" } }),
  qc("c", { health: "at_risk", blocker: { team: "credit", text: "Returned" }, stalled: true }),
  qc("d", {
    openIssueCount: 1,
    waitingOn: { party: "customer", team: "customer", label: "Customer" },
  }),
  qc("e", { owner: null, ownerIsMe: false }),
  qc("f", { owner: null, ownerIsMe: false, reassigned: true, health: "at_risk", stalled: true }),
  qc("g", { status: "declined", outcome: "declined" }),
  qc("h", { status: "ready_for_review", actions: ["release"] }),
  qc("i", { stage: { key: "new", label: "New", description: "" } }),
  qc("j", {
    stage: { key: "follow_up", label: "Follow-up required", description: "" },
    health: "at_risk",
  }),
  qc("k", { stage: { key: "not_started", label: "Not started", description: "" } }),
  qc("l", { stage: { key: "rfi", label: "Waiting on Onboarding", description: "" } }),
  qc("m", { stage: { key: "returned", label: "Returned to Onboarding", description: "" } }),
  qc("n", {
    stage: { key: "in_progress", label: "In progress", description: "" },
    health: "overdue",
  }),
];

const TABS: Record<QueueRole, Partial<Record<QueueTab, string[]>>> = {
  "onboarding.specialist": {
    my_queue: ["a", "b", "c", "d"],
    all_onboarding: ["a", "b", "c", "d", "e"],
    archived: ["g"],
  },
  "onboarding.team_lead": { team_overview: ["a", "b", "c", "d", "e", "f"], incoming: [] },
  "bd.sales_ae": { start_onboarding: ["h"], pending: ["a", "b", "c", "g"] },
  "credit.specialist": { credit_queue: ["i", "j"] },
  "gpo.specialist": { gpo_queue: ["k", "l"] },
  "mdm.specialist": { mdm_queue: ["m", "n"] },
};

function response(role: QueueRole): RoleQueueResponse {
  const tabs = TABS[role];
  return {
    role,
    me: { id: "stf-me", name: "Me" },
    generatedAt: "2026-12-04T00:00:00Z",
    tabs: Object.entries(tabs).map(([id, caseIds]) => ({
      id: id as QueueTab,
      caseIds: caseIds ?? [],
    })),
    cases: CASES,
    incoming: [],
    assignees: [],
    declinedRecently: 0,
    source: { stale: false, lastSyncedAt: null },
  };
}

const ROLES = Object.keys(ROLE_CONFIG) as QueueRole[];
const STAGE_ROLES: QueueRole[] = ["credit.specialist", "gpo.specialist", "mdm.specialist"];

describe("hero numbers lead to the cases behind them", () => {
  it.each(ROLES)("%s: each row's number is the rows its filter shows", (role) => {
    const data = queueData(response(role));
    const hero = ROLE_CONFIG[role].hero(data);
    const first = ROLE_CONFIG[role].tabs[0]!.id;
    let checked = 0;
    for (const card of hero.cards) {
      const body: HeroBody = card.body;
      if (body.kind === "metric") continue;
      for (const row of body.rows) {
        if (!row.apply?.filters || Object.keys(row.apply.filters).length === 0) continue;
        const tab = tabConfig(role, row.apply.tab ?? first);
        const ctx = { usesStage: STAGE_ROLES.includes(role), archive: !!tab.archive };
        const shown = applyFilters(data.tab(tab.id), row.apply.filters, ctx).length;
        const stated = "count" in row ? row.count : row.total; // bars: the filter shows the total
        expect({ card: card.title, row: "label" in row ? row.label : "", shown }).toEqual({
          card: card.title,
          row: "label" in row ? row.label : "",
          shown: stated,
        });
        checked++;
      }
    }
    expect(checked).toBeGreaterThan(0);
  });

  it("the specialist's summary counts what needs attention", () => {
    const hero = ROLE_CONFIG["onboarding.specialist"].hero(
      queueData(response("onboarding.specialist")),
    );
    expect(hero.sub).toBe("You have 4 open cases. 3 require immediate attention.");
    expect(hero.banner).toMatchObject({
      strong: "Emerging trend:",
      text: "Credit delays tied to 2 of 3 at risk cases.",
    });
    expect(hero.cards.map((c) => c.title)).toEqual([
      "My Queue",
      "Case Breakdown",
      "Risk Tracker",
      "My Pipeline Value",
    ]);
    expect(hero.cards[3]?.body).toEqual({ kind: "metric", value: money(7.2e6) });
  });

  it("sales: credit declines lead to the Active tab", () => {
    const hero = ROLE_CONFIG["bd.sales_ae"].hero(queueData(response("bd.sales_ae")));
    const body = hero.cards[0]!.body;
    expect(body.kind).toBe("counts");
    if (body.kind !== "counts") return;
    expect(body.rows[1]).toMatchObject({
      label: "Declined Credit",
      count: 1,
      apply: { tab: "pending", filters: { status: ["declined"] } },
    });
  });
});

describe("filters", () => {
  const ctx = { usesStage: false, archive: false };

  it("filters by flag, waiting party and blocker", () => {
    expect(applyFilters(CASES, { flag: "unassigned" }, ctx).map((c) => c.id)).toEqual(["e"]);
    expect(applyFilters(CASES, { flag: "reassigned" }, ctx).map((c) => c.id)).toEqual(["f"]);
    expect(applyFilters(CASES, { waiting: ["customer"] }, ctx).map((c) => c.id)).toEqual(["d"]);
    expect(applyFilters(CASES, { blocker: ["credit"] }, ctx).map((c) => c.id)).toEqual(["b", "c"]);
    // Any chosen value within a filter matches; filters combine with AND.
    expect(
      applyFilters(CASES, { blocker: ["credit", "gpo"], health: ["overdue", "at_risk"] }, ctx).map(
        (c) => c.id,
      ),
    ).toEqual(["a", "b", "c"]);
    expect(blockerKey(qc("x", { stalled: true }))).toBe("stalled");
  });

  it("matches on keys and ids, never on the text shown", () => {
    const sam = { id: "stf-sam", name: "Sam Lee" };
    const other = { id: "stf-sam-2", name: "Sam Lee" }; // two people, one name
    const list = [
      qc("p", { owner: sam, practice: "Northside" }),
      qc("q", { owner: other, practice: "Northside" }),
      qc("r", { owner: null }),
    ];
    expect(applyFilters(list, { owner: ["stf-sam"] }, ctx).map((c) => c.id)).toEqual(["p"]);
    expect(applyFilters(list, { owner: [NO_OWNER] }, ctx).map((c) => c.id)).toEqual(["r"]);
    expect(applyFilters(list, { owner: ["Sam Lee"] }, ctx)).toEqual([]);
    expect(applyFilters(list, { customer: ["q"] }, ctx).map((c) => c.id)).toEqual(["q"]);
    const j = CASES.find((c) => c.id === "j")!;
    const staged = { usesStage: true, archive: false };
    expect(applyFilters([j], { status: [j.stage!.key] }, staged)).toEqual([j]);
    expect(applyFilters([j], { status: [j.stage!.label] }, staged)).toEqual([]);
    expect(applyFilters([j], { status: [j.status] }, ctx)).toEqual([j]);
  });

  it("names the chosen keys and ids on the chips and in the drawer", () => {
    const sam = { id: "stf-sam", name: "Sam Lee" };
    const list = [qc("p", { owner: sam, practice: "Northside" }), qc("r", { owner: null })];
    const names = filterNames(list, ctx);
    expect(chipLabel("owner", "stf-sam", "Queue Time", names)).toBe(`${FILTERS.owner}: Sam Lee`);
    expect(chipLabel("customer", "p", "Queue Time", names)).toBe(`${FILTERS.customer}: Northside`);
    expect(chipLabel("status", list[0]!.status, "Queue Time", names)).toContain(
      statusOf(list[0]!, ctx),
    );
    const groups = filterGroups(list, {
      ...ctx,
      hasOwner: true,
      hasBlocker: false,
      ageLabel: "Age",
    });
    const owners = groups.find((g) => g.key === "owner")!.options;
    expect(owners).toEqual(
      expect.arrayContaining([
        { value: "stf-sam", label: "Sam Lee" },
        { value: NO_OWNER, label: names.owner[NO_OWNER] },
      ]),
    );
  });

  it("uses the function's stage as the status for Credit, GPO and MDM", () => {
    const j = CASES.find((c) => c.id === "j")!;
    expect(statusOf(j, { usesStage: true, archive: false })).toBe("Follow-up required");
    expect(statusOf(j, ctx)).toBe("In Progress");
    expect(statusOf(CASES.find((c) => c.id === "g")!, { usesStage: false, archive: true })).toBe(
      "Credit declined",
    );
  });

  it("sorts by value by default, largest first, and puts surfaced rows first", () => {
    const sorted = sortCases(CASES.slice(0, 5));
    expect(sorted[0]?.id).toBe("a");
    const surfaced = surfaceFirst(sorted, (c) => !c.owner);
    expect(surfaced[0]?.id).toBe("e");
  });
});

describe("URL search", () => {
  it("keeps known values and drops the rest", () => {
    expect(
      parseQueueSearch({
        tab: "pending",
        health: ["at_risk", "bogus", "at_risk"],
        blocker: "credit",
        flag: "nope",
        role: "portal.admin", // the role is in the path now, not the search
        q: " ",
      }),
    ).toEqual({ tab: "pending", health: ["at_risk"], blocker: ["credit"] });
  });
});

describe("sort from the URL", () => {
  it("keeps a known column and drops anything else", () => {
    expect(parseQueueSearch({ sort: "goLive" }).sort).toBe("goLive");
    for (const sort of ["__proto__", "constructor", "toString", "nope", 5])
      expect(parseQueueSearch({ sort }).sort).toBeUndefined();
  });

  it("allows every column the tables can sort by", () => {
    expect([...SORT_KEYS].sort()).toEqual(
      [...new Set([...Object.keys(SORT_VALUE), ...Object.keys(INCOMING_SORT)])].sort(),
    );
  });

  it("an inherited key falls back to the default order and never throws", () => {
    const rows = CASES.slice(0, 5);
    expect(sortCases(rows, "__proto__")).toEqual(sortCases(rows));
    expect(sortIncoming([], "__proto__")).toEqual([]);
    const two = [
      { id: "i1", practice: "B", size: "Mid", expectedArrival: "2027-01-02", salesRep: "R" },
      { id: "i2", practice: "A", size: "Mid", expectedArrival: "2027-01-01", salesRep: "R" },
    ].map((p) => ({ ...p, priority: "high" as const, estimatedValue: 1 }));
    expect(sortIncoming(two, "__proto__").map((p) => p.id)).toEqual(["i2", "i1"]);
  });
});

describe("applyTarget", () => {
  const lead = ROLE_CONFIG["onboarding.team_lead"].tabs;
  const leadFirst = lead[0]!;
  const incoming = lead.find((t) => t.incoming)!;
  const specialist = ROLE_CONFIG["onboarding.specialist"].tabs;
  const specialistFirst = specialist[0]!;
  const allOnboarding = specialist.find((t) => t.id === "all_onboarding")!;
  const archive = specialist.find((t) => t.archive)!;
  const unassigned = { filters: { flag: "unassigned" as const } };

  it("opens the Team Lead's first tab from Incoming, which has no filters", () => {
    expect(leadFirst.id).toBe("team_overview");
    expect(applyTarget(unassigned, incoming, leadFirst)).toBe("team_overview");
  });

  it("filters the tab in view when it can be filtered", () => {
    expect(applyTarget(unassigned, allOnboarding, specialistFirst)).toBe("all_onboarding");
  });

  it("opens the first tab from the archive", () => {
    expect(applyTarget(unassigned, archive, specialistFirst)).toBe(specialistFirst.id);
  });

  it("keeps a tab the link names", () => {
    expect(applyTarget({ ...unassigned, tab: "all_onboarding" }, archive, specialistFirst)).toBe(
      "all_onboarding",
    );
  });
});

describe("the Team Lead's attention count", () => {
  it("counts a case that is both reassigned and blocked once", () => {
    const both = qc("x", { owner: null, reassigned: true, stalled: true });
    const blocked = qc("y", { stalled: true });
    const fine = qc("z");
    const data = queueData({
      ...response("onboarding.team_lead"),
      tabs: [
        { id: "team_overview", caseIds: ["x", "y", "z"] },
        { id: "incoming", caseIds: [] },
      ],
      cases: [both, blocked, fine],
    });
    const hero = ROLE_CONFIG["onboarding.team_lead"].hero(data);
    expect(hero.sub).toContain("2 require immediate attention.");
    const assignment = hero.cards.find((c) => c.title === "Case Assignment")!;
    expect(assignment.footer).toBe("2 cases need attention");
  });
});
