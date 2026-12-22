import { CaseDetailResponseSchema } from "@mckesson/api-types";
import { beforeEach, describe, expect, it } from "vitest";
import {
  endReturn,
  lastQueue,
  noteCaseOpened,
  rememberQueue,
  resetReturn,
  returningTo,
} from "../../queue/returnTo";
import { caseNav, currentItem } from "../nav";
import { parseCaseSearch } from "../search";
import fixture from "./caseDetail.fixture.json";

const specialist = CaseDetailResponseSchema.parse(fixture.specialist);
const credit = CaseDetailResponseSchema.parse(fixture.credit);

describe("the API's response", () => {
  it("is what the shared schema expects, for both shapes of role", () => {
    expect(specialist.contacts?.length).toBeGreaterThan(0);
    expect(specialist.handoff.map((h) => h.function)).toEqual(["credit", "gpo", "mdm"]);
    // A function role: no customer people, its own function only.
    expect(credit.contacts ?? null).toBeNull();
    expect(credit.handoff.map((h) => h.function)).toEqual(["credit"]);
  });
});

describe("parseCaseSearch", () => {
  it("keeps a role slug and a known section", () => {
    expect(parseCaseSearch({ role: "onboarding-specialist", tab: "tasks" })).toEqual({
      role: "onboarding-specialist",
      tab: "tasks",
    });
  });

  it("drops what it does not know, and the Overview (the default)", () => {
    expect(parseCaseSearch({ role: "../admin", tab: "nope" })).toEqual({});
    expect(parseCaseSearch({ role: 7, tab: "overview" })).toEqual({});
  });
});

describe("caseNav", () => {
  it("gives Onboarding the Overview, with what needs attention, and the Tasks", () => {
    const groups = caseNav(specialist);
    expect(groups.map((g) => g.label)).toEqual(["Case"]);
    expect(groups[0]?.items.map((i) => i.tab)).toEqual(["overview", "tasks"]);
    expect(groups[0]?.items[0]?.count).toBe(specialist.attention.length);
  });

  it("gives every other role the same two sections, with no count on the Overview", () => {
    const sales = { ...specialist, role: "bd.sales_ae" as const, attention: [], openTasks: 1 };
    for (const detail of [credit, sales]) {
      const [caseGroup] = caseNav(detail);
      expect(caseGroup?.items.map((i) => i.tab)).toEqual(["overview", "tasks"]);
      expect(caseGroup?.items[0]?.count).toBeUndefined();
    }
    expect(caseNav(sales)[0]?.items[1]?.count).toBe(1);
  });

  it("counts the open tasks the server says the role sees", () => {
    const groups = caseNav({ ...specialist, openTasks: 3 });
    expect(groups[0]?.items.find((i) => i.tab === "tasks")?.count).toBe(3);
  });

  it("opens the Overview when the address names none", () => {
    const groups = caseNav(credit);
    expect(currentItem(groups, "tasks").tab).toBe("tasks");
    expect(currentItem(groups, undefined).tab).toBe("overview");
  });
});

describe("returning to the dashboard", () => {
  const place = {
    role: "onboarding.specialist" as const,
    search: { tab: "my_queue" as const, q: "lake" },
    page: 2,
    scrollY: 640,
  };

  beforeEach(resetReturn);

  it("gives back the place that was left, once, after a case was opened", () => {
    rememberQueue(place);
    expect(returningTo(place.role, place.search)).toBeNull(); // no case opened yet
    noteCaseOpened();
    expect(returningTo(place.role, { ...place.search })).toEqual(place);
    endReturn();
    expect(returningTo(place.role, place.search)).toBeNull();
    expect(lastQueue()).toEqual(place); // still there for the next case's back link
  });

  it("is not a return when the view or the role is another one", () => {
    rememberQueue(place);
    noteCaseOpened();
    expect(returningTo(place.role, { tab: "my_queue" })).toBeNull();
    expect(returningTo("onboarding.team_lead", place.search)).toBeNull();
  });
});
