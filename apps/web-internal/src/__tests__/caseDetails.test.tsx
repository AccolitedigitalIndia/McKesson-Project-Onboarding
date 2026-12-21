import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { CASE_OUTCOME_LABELS, CASE_STATUS_LABELS, type CaseStatus } from "@mckesson/api-types";
import { authProvider } from "../auth";
import { CASE, OVERVIEW } from "../content/caseCopy";
import fixture from "../features/case/__tests__/caseDetail.fixture.json";
import { rememberQueue, resetReturn } from "../features/queue/returnTo";
import { forgetAccess } from "../lib/access";
import { caseKeys } from "../lib/caseApi";
import { queryClient } from "../lib/queryClient";
import { routeTree } from "../router";

// Case Details behind the real router: which role the case is asked for, what the page shows of
// the answer, and what happens when the case or the role is not the person's.

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;
let roles: string[];
let caseResponse: () => Response | Promise<Response>;
const calls: string[] = [];

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
  const url = String(input);
  calls.push(url);
  if (url.startsWith("/api/access"))
    return json({
      status: "granted",
      roles,
      name: "Sam Specialist",
      email: "",
      tenants: [],
      is_super: false,
    });
  // A function role's own page (its tests are in caseFunction.test.tsx): not loaded here.
  if (url.includes("/functions/")) return json({}, 404);
  if (url.startsWith("/api/cases/")) return caseResponse();
  if (url.startsWith("/api/notifications")) return json({ items: [], unread: 0 });
  return json({}, 404);
});

beforeEach(() => {
  roles = ["onboarding.specialist"];
  caseResponse = () => json(fixture.specialist);
  calls.length = 0;
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("scrollTo", vi.fn()); // jsdom has no scrolling
  vi.spyOn(authProvider, "isAuthenticated").mockReturnValue(true);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  queryClient.clear();
  forgetAccess();
  resetReturn();
  fetchMock.mockClear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function renderAt(path: string) {
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  await act(async () => {
    root.render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    await router.load();
  });
  // The case query, then the address update it leads to.
  for (let i = 0; i < 5; i++) await act(async () => new Promise((r) => setTimeout(r, 0)));
  return router;
}

const caseCalls = () =>
  calls.filter((u) => u.startsWith("/api/cases/") && !u.includes("/functions/"));
const region = (name: string) =>
  Array.from(container.querySelectorAll("section")).find(
    (s) => s.getAttribute("aria-label") === name || s.querySelector("h2")?.textContent === name,
  );

describe("Case Details", () => {
  it("shows the case header and the Overview for an Onboarding Specialist", async () => {
    const router = await renderAt("/internal/cases/c05");

    expect(container.querySelector("h1")?.textContent).toBe("Lakeshore Orthopedics");
    // Action items: what the server says needs attention, the viewer's next step marked.
    const actions = region(OVERVIEW.actionsTitle)!;
    const items = Array.from(actions.querySelectorAll("li"));
    expect(items).toHaveLength(fixture.specialist.attention.length);
    expect(items[0]?.textContent).toContain(
      OVERVIEW.nextMark(fixture.specialist.attention[0]!.title),
    );
    expect(items[1]?.querySelector('[data-type="paused"]')).toBeTruthy();
    // Items here fall under the filters' categories, so the filters show.
    expect(actions.querySelector(`[aria-label="${OVERVIEW.filterLabel}"]`)).toBeTruthy();
    // Only "All" and the categories an item falls under are offered.
    const offered = Array.from(
      actions.querySelectorAll(`[aria-label="${OVERVIEW.filterLabel}"] button`),
    ).map((b) => b.textContent);
    const category: Record<string, string> = {
      error: OVERVIEW.filters.critical,
      success: OVERVIEW.filters.success,
      warning: OVERVIEW.filters.warning,
      paused: OVERVIEW.filters.paused,
    };
    const present = new Set(
      Array.from(actions.querySelectorAll("li [data-type]")).map(
        (el) => category[el.getAttribute("data-type") ?? ""],
      ),
    );
    expect(offered).toEqual(
      [OVERVIEW.filters.all, ...Object.values(category)].filter(
        (label) => label === OVERVIEW.filters.all || present.has(label),
      ),
    );
    expect(offered.length).toBeLessThan(5);
    // At a glance: the customer's people, activity, dates and records as tiles.
    const tiles = Array.from(region(OVERVIEW.glanceTitle)!.querySelectorAll("li > div > h3")).map(
      (h) => h.textContent,
    );
    expect(tiles).toEqual([
      OVERVIEW.teamTitle,
      OVERVIEW.activityTitle,
      OVERVIEW.datesTitle,
      OVERVIEW.recordsTitle,
    ]);
    expect(region(OVERVIEW.handoffTitle)?.querySelectorAll("h3")).toHaveLength(3);
    // The address now names the role the server opened the case in.
    expect(router.state.location.search).toEqual({ role: "onboarding-specialist" });
    const nav = container.querySelector(`nav[aria-label="${CASE.navLabel}"]`);
    expect(nav?.querySelector('[aria-current="page"]')?.textContent).toContain("Overview");
  });

  it("lists the owner, the sales rep and the primary contact in the rail, with the way to every contact", async () => {
    await renderAt("/internal/cases/c05");
    const toggle = Array.from(container.querySelectorAll("aside button")).find(
      (b) => b.textContent === CASE.people,
    )!;
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    const people = document.getElementById(toggle.getAttribute("aria-controls")!)!;
    const rows = Array.from(people.querySelectorAll("li")).map((li) => li.textContent);
    expect(rows[0]).toContain(CASE.owner);
    expect(rows[1]).toContain(CASE.salesRep);
    expect(rows[2]).toContain(CASE.primaryContact);
    expect(rows[2]).toContain("Dana Lee");
    // Everyone the customer has on the case is one click away, in a drawer.
    const all = Array.from(people.querySelectorAll("button")).find(
      (b) => b.textContent === CASE.viewContacts,
    )!;
    await act(async () => all.click());
    const drawer = document.querySelector("dialog[open]")!;
    expect(drawer.textContent).toContain(OVERVIEW.contactsDrawer);
    expect(drawer.querySelectorAll("li")).toHaveLength(fixture.specialist.contacts.length);
    await act(async () => drawer.querySelector("button")!.click());

    await act(async () => (toggle as HTMLButtonElement).click());
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(people.hidden).toBe(true);
  });

  it("says a cancelled case is cancelled, not the status it was cancelled in", async () => {
    caseResponse = () =>
      json({
        ...fixture.specialist,
        readOnly: true,
        case: { ...fixture.specialist.case, outcome: "cancelled" },
      });
    await renderAt("/internal/cases/c05");

    const header = container.querySelector("aside")!.textContent!;
    expect(header).toContain(CASE_OUTCOME_LABELS.cancelled);
    expect(header).not.toContain(CASE_STATUS_LABELS[fixture.specialist.case.status as CaseStatus]);
  });

  it("shows a function role its own milestones and no customer people", async () => {
    roles = ["credit.specialist"];
    caseResponse = () => json(fixture.credit);
    await renderAt("/internal/cases/c04?role=credit-specialist");

    expect(caseCalls()).toEqual(["/api/cases/c04?role=credit.specialist"]);
    expect(region(OVERVIEW.handoffTitle)?.querySelectorAll("h3")).toHaveLength(1);
    // The one action item is the viewer's next step, under none of the filters' categories:
    // the filters are not shown.
    const actions = region(OVERVIEW.actionsTitle)!;
    expect(actions.querySelectorAll("li")).toHaveLength(1);
    expect(actions.querySelector(`[aria-label="${OVERVIEW.filterLabel}"]`)).toBeNull();
    // No customer tile for a function role: activity, dates and records only.
    const glance = region(OVERVIEW.glanceTitle)!.textContent;
    expect(glance).not.toContain(OVERVIEW.contactTitle);
    expect(glance).not.toContain(OVERVIEW.teamTitle);
    expect(glance).toContain(OVERVIEW.datesTitle);
    // No primary contact in the rail either, and so nobody to email or call.
    expect(container.querySelector("aside")?.textContent).not.toContain(CASE.primaryContact);
    expect(container.querySelector('aside a[href^="mailto:"], aside a[href^="tel:"]')).toBeNull();
    const nav = container.querySelector(`nav[aria-label="${CASE.navLabel}"]`);
    // The rail has the two sections every role has.
    expect(Array.from(nav!.querySelectorAll("a")).map((a) => a.textContent)).toEqual([
      "Overview",
      expect.stringContaining("Tasks"),
    ]);
  });

  it("opens in the role the address names, and leads back to the dashboard that was left", async () => {
    roles = ["onboarding.specialist", "onboarding.team_lead"];
    caseResponse = () => json({ ...fixture.specialist, role: "onboarding.team_lead" });
    rememberQueue({
      role: "onboarding.team_lead",
      search: { q: "lake" },
      page: 1,
      scrollY: 0,
    });
    // As the dashboard's links do: the role is in the address.
    await renderAt("/internal/cases/c05?role=onboarding-team-lead");

    expect(caseCalls()[0]).toBe("/api/cases/c05?role=onboarding.team_lead");
    // The way back is the view that was left.
    const back = container.querySelector("aside a");
    expect(back?.getAttribute("href")).toBe("/internal/dashboard/onboarding-team-lead?q=lake");
    // And it reads the same whichever tab that was.
    expect(back?.textContent).toBe("My Queue");
  });

  it("does not put a case back in the cache when its answer arrives after sign-out", async () => {
    // The first, roleless request is still on its way when the cache is cleared (sign-out).
    let answer: (r: Response) => void = () => {};
    let asked = 0;
    caseResponse = () =>
      asked++ === 0
        ? new Promise<Response>((resolve) => (answer = resolve))
        : new Promise<Response>(() => {});
    await renderAt("/internal/cases/c05");
    queryClient.clear();
    await act(async () => answer(json(fixture.specialist)));
    for (let i = 0; i < 5; i++) await act(async () => new Promise((r) => setTimeout(r, 0)));
    expect(
      queryClient.getQueryData(caseKeys.detail("c05", "onboarding.specialist")),
    ).toBeUndefined();
  });

  it("does not take a role from the dashboard that was open before", async () => {
    // A link with no role (a notification, an email): the server chooses among the person's
    // roles, whatever dashboard they looked at last.
    roles = ["onboarding.specialist", "onboarding.team_lead"];
    rememberQueue({ role: "onboarding.team_lead", search: {}, page: 1, scrollY: 0 });
    await renderAt("/internal/cases/c05");
    expect(caseCalls()[0]).toBe("/api/cases/c05");
  });

  it("names no role when the person did not come from a dashboard", async () => {
    await renderAt("/internal/cases/c05");
    expect(caseCalls()[0]).toBe("/api/cases/c05");
  });

  it("stays on screen while the address takes the role the server chose", async () => {
    // The first answer names the role; the page then asks again under that role. That second
    // request never answers here: the case must still be showing, not a loading skeleton.
    let asked = 0;
    caseResponse = () =>
      asked++ === 0 ? json(fixture.specialist) : new Promise<Response>(() => {});
    const router = await renderAt("/internal/cases/c05");
    expect(router.state.location.search).toMatchObject({ role: "onboarding-specialist" });
    expect(container.querySelector(`[aria-label="${CASE.loading}"]`)).toBeNull();
    expect(container.querySelector("aside")?.textContent).toContain(
      fixture.specialist.case.practice,
    );
  });

  it("sends a role the person does not hold to access denied, without asking for the case", async () => {
    const router = await renderAt("/internal/cases/c05?role=credit-specialist");

    expect(router.state.location.pathname).toBe("/access-denied");
    expect(caseCalls()).toEqual([]);
  });

  it("takes the case down at once when a refresh is refused", async () => {
    await renderAt("/internal/cases/c05?role=onboarding-specialist");
    expect(container.textContent).toContain(fixture.specialist.case.practice);
    // The role is no longer the person's: a 403 on refresh.
    caseResponse = () => json({ detail: "not_allowed" }, 403);
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ["staff", "case"] });
    });
    for (let i = 0; i < 5; i++) await act(async () => new Promise((r) => setTimeout(r, 0)));
    expect(container.textContent).not.toContain(fixture.specialist.case.practice);
    expect(container.querySelector('a[href^="mailto:"]')).toBeNull();
  });

  it("takes the case down when a refresh says it is gone", async () => {
    await renderAt("/internal/cases/c05?role=onboarding-specialist");
    expect(container.textContent).toContain(fixture.specialist.case.practice);
    // The person lost sight of the case (its tenant, its role, the queue): a 404 on refresh.
    caseResponse = () => json({ detail: "Case not found" }, 404);
    await act(async () => {
      await queryClient.invalidateQueries();
    });
    for (let i = 0; i < 5; i++) await act(async () => new Promise((r) => setTimeout(r, 0)));
    expect(container.textContent).toContain(CASE.notFoundTitle);
    expect(container.textContent).not.toContain(fixture.specialist.case.practice);
    expect(container.querySelector('a[href^="mailto:"]')).toBeNull();
  });

  it("says so when the case is not one this role may open", async () => {
    caseResponse = () => json({ detail: "Case not found" }, 404);
    const router = await renderAt("/internal/cases/zzz");

    expect(router.state.location.pathname).toBe("/internal/cases/zzz");
    expect(container.textContent).toContain(CASE.notFoundTitle);
    expect(caseCalls()).toHaveLength(1); // not retried
  });
});
