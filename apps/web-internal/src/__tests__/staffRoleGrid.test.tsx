import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ROLE_ADMIN, ROLE_GRID } from "../content/staffCopy";
import { SEARCH_DELAY_MS, StaffRoleGrid } from "../components/app/StaffRoleGrid";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The staff grid: the real component and the real calls, fetch replaced by a fake of the three
// resources. 12 people, so that ten to a page makes two pages.
const person = (n: number) => ({
  uid: `u${String(n).padStart(2, "0")}`,
  email: `person${n}@example.com`,
  display_name: `Person ${String(n).padStart(2, "0")}`,
  status: n === 12 ? "disabled" : "active",
});
const PEOPLE = Array.from({ length: 12 }, (_, i) => person(i + 1));
const ROLES = [
  {
    uid: "g-spec",
    group_name: "onboarding.specialist",
    role_type: "internal",
    description: null,
    is_active: true,
  },
  {
    uid: "g-lead",
    group_name: "onboarding.team_lead",
    role_type: "internal",
    description: null,
    is_active: true,
  },
  {
    uid: "g-gone",
    group_name: "onboarding.retired",
    role_type: "internal",
    description: null,
    is_active: false,
  },
];

let held: { uid: string; user_uid: string; group_uid: string; tenant_uid: string }[];
let failStaff: boolean;
let holdAssignments: Promise<void> | null;
let holdStaff: Promise<void> | null;
let qc: QueryClient;
let people: typeof PEOPLE;
const calls: string[] = [];
let container: HTMLDivElement;
let root: Root;

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const fetchFake = vi.fn(async (url: string) => {
  calls.push(url);
  const [path, query = ""] = url.split("?");
  const params = new URLSearchParams(query);
  if (path === "/api/admin/access/users") {
    if (failStaff) return json(503, { code: "x" });
    if (holdStaff && Number(params.get("offset")) > 0) await holdStaff;
    const limit = Number(params.get("limit"));
    const offset = Number(params.get("offset") ?? 0);
    const needle = (params.get("q") ?? "").trim().toLowerCase();
    const found = needle
      ? people.filter(
          (p) =>
            p.display_name.toLowerCase().includes(needle) || p.email.toLowerCase().includes(needle),
        )
      : people;
    return json(200, { items: found.slice(offset, offset + limit), total: found.length });
  }
  if (path === "/api/admin/access/auth-groups") return json(200, { items: ROLES, total: 2 });
  if (path === "/api/admin/access/user-groups") {
    if (holdAssignments && params.getAll("user_uid").includes("u11")) await holdAssignments;
    const wanted = params.getAll("user_uid");
    const items = held.filter((a) => wanted.includes(a.user_uid));
    return json(200, { items, total: items.length });
  }
  return json(404, {});
});

beforeEach(() => {
  people = PEOPLE;
  held = [
    { uid: "a1", user_uid: "u01", group_uid: "g-spec", tenant_uid: "t" },
    { uid: "a2", user_uid: "u01", group_uid: "g-lead", tenant_uid: "t" },
    { uid: "a3", user_uid: "u02", group_uid: "g-gone", tenant_uid: "t" }, // an inactive role
    { uid: "a4", user_uid: "u11", group_uid: "g-spec", tenant_uid: "t" }, // on page 2
  ];
  failStaff = false;
  holdAssignments = null;
  holdStaff = null;
  calls.length = 0;
  vi.stubGlobal("fetch", fetchFake);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  vi.useRealTimers();
  act(() => root.unmount());
  container.remove();
  fetchFake.mockClear();
  vi.unstubAllGlobals();
});

// Real time, or the fake clock once a test has switched it on (see `fakeClock`).
const pause = (ms: number) =>
  act(async () => {
    if (vi.isFakeTimers()) await vi.advanceTimersByTimeAsync(ms);
    else await new Promise((r) => setTimeout(r, ms));
  });

async function quiet() {
  for (let i = 0; i < 8; i++) await pause(10);
}

// The search tests run on a fake clock from after the first render: no real waiting, no flakiness.
const fakeClock = () => vi.useFakeTimers();

async function render() {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={qc}>
        <StaffRoleGrid />
      </QueryClientProvider>,
    );
  });
  await quiet();
}

const rows = () => [...container.querySelectorAll("tbody tr")];
const cells = (row: Element) => [...row.children].map((c) => c.textContent);
const button = (label: string) =>
  [...container.querySelectorAll("button")].find((b) => b.textContent === label)!;

async function press(label: string) {
  await act(async () => {
    button(label).click();
  });
  await quiet();
}

const searchBox = () => document.getElementById("staff-grid-search") as HTMLInputElement | null;

async function typeSearch(text: string) {
  await act(async () => {
    const box = searchBox()!;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(box, text);
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

const wait = pause;

const staffCalls = () => calls.filter((c) => c.startsWith("/api/admin/access/users"));

describe("the staff grid", () => {
  it("lists a page of people with their roles, in names, sorted", async () => {
    await render();

    expect(rows()).toHaveLength(10);
    expect(cells(rows()[0]!)).toEqual([
      "Person 01",
      "person1@example.com",
      ROLE_GRID.status.active,
      "onboarding.specialistonboarding.team_lead",
      ROLE_GRID.manage,
    ]);
    expect(cells(rows()[2]!)[3]).toBe(ROLE_GRID.noRoles);
    expect(cells(rows()[1]!)[3]).toBe("onboarding.retired"); // an inactive role is still named
    expect(container.textContent).toContain(ROLE_GRID.range(1, 10, 12));
    expect(container.textContent).toContain(ROLE_GRID.pageLabel(1, 2));
  });

  it("names a role that is not in the list as unknown", async () => {
    held.push({ uid: "a8", user_uid: "u03", group_uid: "g-missing", tenant_uid: "t" });
    await render();
    expect(cells(rows()[2]!)[3]).toBe(ROLE_GRID.unknownRole);
  });

  it("keeps the labels in step with the rows while the next page loads", async () => {
    await render();
    fakeClock();
    let release!: () => void;
    holdStaff = new Promise<void>((resolve) => {
      release = resolve;
    });
    await press(ROLE_GRID.next); // asked for, not here yet
    expect(container.textContent).toContain(ROLE_GRID.range(1, 10, 12)); // still the rows on screen
    expect(container.textContent).toContain(ROLE_GRID.pageLabel(1, 2));
    expect(cells(rows()[0]!)[0]).toBe("Person 01");
    expect(container.querySelector("table")!.getAttribute("aria-busy")).toBe("true");

    release();
    await quiet();
    expect(container.textContent).toContain(ROLE_GRID.range(11, 12, 12));
    expect(container.textContent).toContain(ROLE_GRID.pageLabel(2, 2));
    expect(cells(rows()[0]!)[0]).toBe("Person 11");
  });

  it("shows a failed page above a pagination that is still there, and retries from it", async () => {
    await render();
    fakeClock();
    const next = button(ROLE_GRID.next);
    next.focus();
    failStaff = true;
    await press(ROLE_GRID.next);

    expect(container.textContent).toContain(ROLE_GRID.loadFailed);
    expect(button(ROLE_GRID.next)).toBe(next); // the pagination did not go away
    expect(document.activeElement).toBe(next); // and neither did the focus
    expect(container.querySelector("table")).toBeNull();

    failStaff = false;
    await press(ROLE_GRID.next); // Next again is the retry
    expect(container.textContent).not.toContain(ROLE_GRID.loadFailed);
    expect(cells(rows()[0]!)[0]).toBe("Person 11");
  });

  it("goes back to the last page when the list has got shorter", async () => {
    await render();
    await press(ROLE_GRID.next);
    expect(cells(rows()[0]!)[0]).toBe("Person 11");

    people = PEOPLE.slice(0, 5); // page 2 no longer exists
    await act(async () => {
      await qc.invalidateQueries();
    });
    await quiet();
    expect(rows()).toHaveLength(5);
    expect(container.textContent).toContain(ROLE_GRID.pageLabel(1, 1));
    expect(calls.at(-1)).toBeDefined();
  });

  it("shows a role once when the person holds it in two tenants", async () => {
    held.push({ uid: "a9", user_uid: "u01", group_uid: "g-spec", tenant_uid: "other" });
    await render();
    expect(cells(rows()[0]!)[3]).toBe("onboarding.specialistonboarding.team_lead"); // not twice
    expect(rows()[0]!.querySelectorAll("li")).toHaveLength(2);
  });

  it("asks for the roles of the whole page in one call, not one per row", async () => {
    await render();

    const roleCalls = calls.filter((c) => c.startsWith("/api/admin/access/user-groups"));
    expect(roleCalls).toHaveLength(1);
    expect(roleCalls[0]!.match(/user_uid=/g)).toHaveLength(10);
  });

  it("moves to the next page and back", async () => {
    await render();
    await press(ROLE_GRID.next);

    expect(calls.some((c) => c.includes("limit=10&offset=10"))).toBe(true);
    expect(rows()).toHaveLength(2);
    expect(cells(rows()[0]!)[0]).toBe("Person 11");
    expect(cells(rows()[0]!)[3]).toBe("onboarding.specialist");
    expect(cells(rows()[1]!)[2]).toBe(ROLE_GRID.status.disabled);
    expect(container.textContent).toContain(ROLE_GRID.range(11, 12, 12));
    expect(button(ROLE_GRID.next).getAttribute("aria-disabled")).toBe("true");

    await press(ROLE_GRID.previous);
    expect(cells(rows()[0]!)[0]).toBe("Person 01");
    expect(button(ROLE_GRID.previous).getAttribute("aria-disabled")).toBe("true");
  });

  it("does not go before the first page", async () => {
    await render();
    await press(ROLE_GRID.previous);

    expect(cells(rows()[0]!)[0]).toBe("Person 01");
    expect(calls.some((c) => c.includes("offset=-"))).toBe(false);
  });

  it("changes the page size and starts again from the first page", async () => {
    await render();
    await press(ROLE_GRID.next);
    const size = document.getElementById("staff-grid-size") as HTMLSelectElement;
    await act(async () => {
      size.value = "25";
      size.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await quiet();

    expect(calls.some((c) => c.includes("limit=25&offset=0"))).toBe(true);
    expect(rows()).toHaveLength(12);
    expect(container.textContent).toContain(ROLE_GRID.pageLabel(1, 1));
  });

  it("says so when there is nobody, and when the staff cannot be loaded", async () => {
    people = [];
    await render();
    expect(container.textContent).toContain(ROLE_GRID.empty);
    expect(container.textContent).not.toContain(ROLE_GRID.noMatch);
    expect(searchBox()).not.toBeNull(); // the search box stays while there is nothing to list

    act(() => root.unmount());
    root = createRoot(container);
    people = PEOPLE;
    failStaff = true;
    await render();
    expect(container.textContent).toContain(ROLE_GRID.loadFailed);
  });
  it("labels the search box and asks the server only after the typing pauses", async () => {
    await render();
    fakeClock();
    const box = searchBox()!;
    expect(box.type).toBe("search");
    expect(container.textContent).toContain(ROLE_GRID.searchLabel);
    expect(container.textContent).toContain(ROLE_GRID.searchHint);
    expect(staffCalls()).toHaveLength(1);

    await typeSearch("p");
    await typeSearch("person 0");
    await typeSearch("Person 07");
    await wait(SEARCH_DELAY_MS / 3);
    expect(staffCalls()).toHaveLength(1); // still typing: nothing sent yet

    await wait(SEARCH_DELAY_MS + 100);
    await quiet();
    const sent = staffCalls();
    expect(sent).toHaveLength(2);
    expect(sent[1]).toContain("q=Person%2007");
    expect(rows()).toHaveLength(1);
    expect(cells(rows()[0]!)[0]).toBe("Person 07");
    expect(container.textContent).toContain(ROLE_GRID.range(1, 1, 1));
    expect(searchBox()).toBe(box); // the same element: typing never loses focus
  });

  it("goes back to the first page when the search text changes", async () => {
    await render();
    fakeClock();
    await press(ROLE_GRID.next);
    expect(cells(rows()[0]!)[0]).toBe("Person 11");

    await typeSearch("person");
    await wait(SEARCH_DELAY_MS + 100);
    await quiet();

    const last = staffCalls().at(-1)!;
    expect(last).toContain("offset=0");
    expect(last).toContain("q=person");
    expect(cells(rows()[0]!)[0]).toBe("Person 01");
    expect(container.textContent).toContain(ROLE_GRID.pageLabel(1, 2));
  });

  it("sends no q for a blank search and says nobody matches for a search with no result", async () => {
    await render();
    fakeClock();
    await typeSearch("zzz");
    await wait(SEARCH_DELAY_MS + 100);
    await quiet();

    expect(container.textContent).toContain(ROLE_GRID.noMatch);
    expect(container.textContent).not.toContain(ROLE_GRID.empty);
    expect(searchBox()!.value).toBe("zzz");

    await typeSearch("   ");
    await wait(SEARCH_DELAY_MS + 100);
    await quiet();
    expect(staffCalls().at(-1)).not.toContain("q=");
    expect(rows()).toHaveLength(10);
  });

  it("sends nothing when the text is typed and then put back before the pause ends", async () => {
    await render();
    fakeClock();
    await typeSearch("ab");
    await wait(SEARCH_DELAY_MS / 2);
    await typeSearch("");
    await wait(SEARCH_DELAY_MS * 2);
    await quiet();
    expect(staffCalls()).toHaveLength(1); // only the first load
  });

  it("sends nothing for a search typed just before the grid goes away", async () => {
    await render();
    fakeClock();
    await typeSearch("person");
    act(() => root.unmount());
    await wait(SEARCH_DELAY_MS * 2);
    expect(staffCalls()).toHaveLength(1);
    root = createRoot(container); // the cleanup unmounts again
  });

  it("never shows the previous page's roles (or 'No roles') for the next page's people", async () => {
    await render();
    fakeClock();
    let release!: () => void;
    holdAssignments = new Promise<void>((resolve) => {
      release = resolve;
    });
    const next = button(ROLE_GRID.next);
    next.focus();
    await press(ROLE_GRID.next); // the people of page 2 arrive, their roles are still on the way
    expect(container.textContent).not.toContain(ROLE_GRID.noRoles);
    expect(container.textContent).not.toContain("Person 01"); // nor the old rows
    expect(cells(rows()[0]!)[0]).toBe("Person 11");
    expect(cells(rows()[0]!)[3]).toBe(ROLE_GRID.loading); // the table waits in its cells
    expect(container.querySelector("table")!.getAttribute("aria-busy")).toBe("true");
    // The pagination stays, so the keyboard focus is where the user left it.
    expect(button(ROLE_GRID.next)).toBe(next);
    expect(document.activeElement).toBe(next);

    release();
    await quiet();
    expect(cells(rows()[0]!)[0]).toBe("Person 11");
    expect(cells(rows()[0]!)[3]).toBe("onboarding.specialist");
    expect(container.querySelector("table")!.getAttribute("aria-busy")).toBe("false");
  });

  it("opens the roles popup of the person in the row, and closes it", async () => {
    await render();
    const second = rows()[1]!.querySelector("button")!;
    expect(second.getAttribute("aria-label")).toBe(ROLE_GRID.manageLabel("Person 02"));
    expect(document.querySelector("dialog")!.hasAttribute("open")).toBe(false);

    await act(async () => {
      second.click();
    });
    await quiet();

    const dialog = document.querySelector("dialog")!;
    expect(dialog.hasAttribute("open")).toBe(true);
    expect(dialog.textContent).toContain(ROLE_ADMIN.rolesTitle("Person 02"));
    expect(calls.some((c) => c.includes("user_uid=u02&limit=100"))).toBe(true);

    await act(async () => {
      [...dialog.querySelectorAll("button")]
        .find((b) => b.textContent === ROLE_ADMIN.close)!
        .click();
    });
    expect(dialog.hasAttribute("open")).toBe(false);
    expect(dialog.textContent).toBe("");
  });
});
