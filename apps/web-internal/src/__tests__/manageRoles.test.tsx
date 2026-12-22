import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ROLE_ADMIN, ROLE_GRID } from "../content/staffCopy";
import { StaffRoleGrid } from "../components/app/StaffRoleGrid";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The "Manage roles" popup of the staff grid: the real components and the real calls, with fetch
// replaced by a small fake of the three resources (staff, roles, assignments).
const ANA = { uid: "u-ana", email: "ana@example.com", display_name: "Ana Lopez", status: "active" };
const BEN = { uid: "u-ben", email: "ben@example.com", display_name: "Ben Ito", status: "active" };
const SPEC = {
  uid: "g-spec",
  group_name: "onboarding.specialist",
  role_type: "internal",
  description: "Onboarding Specialist",
  is_active: true,
};
const LEAD = {
  uid: "g-lead",
  group_name: "onboarding.team_lead",
  role_type: "internal",
  description: null,
  is_active: true,
};
const PRIMARY = {
  uid: "g-primary",
  group_name: "primary",
  role_type: "external",
  description: "Customer contact",
  is_active: true,
};

const GONE = {
  uid: "g-gone",
  group_name: "onboarding.retired",
  role_type: "internal",
  description: null,
  is_active: false,
};

let container: HTMLDivElement;
let root: Root;
let qc: QueryClient;
let assignments: { uid: string; user_uid: string; group_uid: string; tenant_uid: string }[];
let failNext: { status: number; body: unknown } | null;
let slowAdd: Promise<void> | null;
const calls: { method: string; url: string; body?: unknown }[] = [];

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const fetchFake = vi.fn(async (url: string, init?: RequestInit) => {
  const method = init?.method ?? "GET";
  calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
  if (slowAdd && method === "POST") await slowAdd;
  if (failNext && method !== "GET") {
    const failure = failNext;
    failNext = null;
    return json(failure.status, failure.body);
  }
  const path = url.split("?")[0]!;
  const params = new URL(url, "http://x").searchParams;
  if (path === "/api/admin/access/users") return json(200, { items: [ANA, BEN], total: 2 });
  if (path === "/api/admin/access/auth-groups") {
    return json(200, { items: [SPEC, LEAD, PRIMARY, GONE], total: 4 });
  }
  if (path === "/api/admin/access/user-groups" && method === "GET") {
    const wanted = params.getAll("user_uid");
    const items = assignments.filter((a) => wanted.includes(a.user_uid));
    return json(200, { items, total: items.length });
  }
  if (path === "/api/admin/access/user-groups" && method === "POST") {
    const body = JSON.parse(String(init!.body));
    assignments.push({
      uid: `a-${assignments.length + 1}`,
      user_uid: body.user_uid,
      group_uid: body.group_uid,
      tenant_uid: "t-ps",
    });
    return json(201, {});
  }
  if (path.startsWith("/api/admin/access/user-groups/") && method === "DELETE") {
    const uid = path.split("/").pop();
    assignments = assignments.filter((a) => a.uid !== uid);
    return new Response(null, { status: 204 });
  }
  return json(404, {});
});

beforeEach(() => {
  vi.useFakeTimers();
  assignments = [{ uid: "a-1", user_uid: "u-ana", group_uid: "g-spec", tenant_uid: "t-ps" }];
  failNext = null;
  slowAdd = null;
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

// Query results reach the page a tick after the answer, and only an act() that ends flushes them.
// The clock is fake (no real waiting): `quiet` moves it on.
async function quiet() {
  for (let i = 0; i < 8; i++) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10);
    });
  }
}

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

const dialog = () => document.querySelector("dialog")!;

async function manage(name: string) {
  const open = container.querySelector<HTMLButtonElement>(
    `button[aria-label="${ROLE_GRID.manageLabel(name)}"]`,
  )!;
  await act(async () => {
    open.click();
  });
  await quiet();
}

async function chooseRole(uid: string) {
  const select = document.getElementById("role-admin-add") as HTMLSelectElement;
  await act(async () => {
    select.value = uid;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

async function addRole() {
  await act(async () => {
    dialog().querySelector("form")!.requestSubmit();
  });
  await quiet();
}

const removeButton = () => dialog().querySelector<HTMLButtonElement>("ul button")!;

// Remove asks first: the click on Remove only shows the question, "Yes, remove" does it.
async function removeRole() {
  await act(async () => {
    removeButton().click();
  });
  await act(async () => {
    [...dialog().querySelectorAll<HTMLButtonElement>("ul button")]
      .find((b) => b.textContent === ROLE_ADMIN.confirmYes)!
      .click();
  });
}
const pills = (row: number) =>
  container.querySelectorAll("tbody tr")[row]!.children[3]!.textContent;

describe("the manage roles popup", () => {
  it("shows the person's roles by name, with the role's own description", async () => {
    await render();
    await manage("Ana Lopez");

    expect(dialog().textContent).toContain(ROLE_ADMIN.rolesTitle("Ana Lopez"));
    expect(dialog().querySelector("ul")!.textContent).toContain("onboarding.specialist");
    expect(dialog().querySelector("ul")!.textContent).toContain("Onboarding Specialist");
    expect(calls.some((c) => c.url.includes("user_uid=u-ana&limit=100"))).toBe(true);
  });

  it("offers only staff roles the person does not hold yet", async () => {
    await render();
    await manage("Ana Lopez");

    const offered = [...document.querySelectorAll("#role-admin-add option")].map(
      (o) => o.textContent,
    );
    expect(offered).toEqual([ROLE_ADMIN.addPlaceholder, "onboarding.team_lead"]); // not "primary", not the held one
  });

  it("adds the chosen role, shows it, and refreshes the grid behind the popup", async () => {
    await render();
    await manage("Ben Ito");
    expect(dialog().textContent).toContain(ROLE_ADMIN.noRoles);
    expect(pills(1)).toBe(ROLE_GRID.noRoles);

    await chooseRole("g-lead");
    await addRole();

    const post = calls.find((c) => c.method === "POST")!;
    expect(post.url).toBe("/api/admin/access/user-groups");
    expect(post.body).toEqual({ user_uid: "u-ben", group_uid: "g-lead" });
    expect(dialog().textContent).toContain(ROLE_ADMIN.added("onboarding.team_lead"));
    expect(dialog().querySelector("ul")!.textContent).toContain("onboarding.team_lead");
    expect(pills(1)).toBe("onboarding.team_lead");
  });

  it("asks for a role first and sends nothing without one", async () => {
    await render();
    await manage("Ben Ito");
    await addRole();

    expect(dialog().textContent).toContain(ROLE_ADMIN.chooseRole);
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("removes a role and refreshes the grid behind the popup", async () => {
    await render();
    await manage("Ana Lopez");

    expect(removeButton().getAttribute("aria-label")).toBe(
      ROLE_ADMIN.removeLabel("onboarding.specialist", "Ana Lopez (ana@example.com)"),
    );
    await removeRole();
    await quiet();

    expect(calls.find((c) => c.method === "DELETE")!.url).toBe("/api/admin/access/user-groups/a-1");
    expect(dialog().textContent).toContain(ROLE_ADMIN.removed("onboarding.specialist"));
    expect(dialog().textContent).toContain(ROLE_ADMIN.noRoles);
    expect(pills(0)).toBe(ROLE_GRID.noRoles);
  });

  it.each([
    [409, "already_assigned", ROLE_ADMIN.errors.already_assigned],
    [422, "not_a_member", ROLE_ADMIN.errors.not_a_member],
    [422, "role_not_for_staff", ROLE_ADMIN.errors.role_not_for_staff],
    [422, "role_has_no_permissions", ROLE_ADMIN.errors.role_has_no_permissions],
    [403, "access_denied", ROLE_ADMIN.forbidden],
    [503, "x", ROLE_ADMIN.unavailable],
    [500, "internal_error", ROLE_ADMIN.failed],
    [500, "constructor", ROLE_ADMIN.failed], // a name every object has is no error code of ours
  ])("says what went wrong for a %i %s answer to an add", async (status, code, text) => {
    await render();
    await manage("Ben Ito");
    failNext = { status, body: { code, message: "<img src=x>" } };
    await chooseRole("g-lead");
    await addRole();

    expect(dialog().textContent).toContain(text);
    expect(document.body.innerHTML).not.toContain("<img"); // the service's own text is never shown
    expect(dialog().textContent).not.toContain(ROLE_ADMIN.added("onboarding.team_lead"));
  });

  it("asks before removing, and a No leaves the role where it is", async () => {
    await render();
    await manage("Ana Lopez");
    await act(async () => {
      removeButton().click();
    });
    expect(dialog().textContent).toContain(ROLE_ADMIN.confirmRemove("onboarding.specialist"));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false); // the first click sends nothing
    await act(async () => {
      [...dialog().querySelectorAll<HTMLButtonElement>("ul button")]
        .find((b) => b.textContent === ROLE_ADMIN.confirmNo)!
        .click();
    });
    expect(dialog().textContent).not.toContain(ROLE_ADMIN.confirmRemove("onboarding.specialist"));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    expect(pills(0)).toContain("onboarding.specialist");
  });

  it("keeps the keyboard focus on the question, and puts it back after Cancel or an answer", async () => {
    await render();
    await manage("Ana Lopez");
    const remove = removeButton();
    await act(async () => {
      remove.click();
    });
    await quiet();

    const yes = dialog().querySelector<HTMLButtonElement>("ul button")!;
    expect(document.activeElement).toBe(yes); // Remove is gone: the focus moved to the answer
    expect(yes.textContent).toBe(ROLE_ADMIN.confirmYes);
    expect(yes.getAttribute("aria-label")).toBe(
      ROLE_ADMIN.confirmYesLabel("onboarding.specialist", "Ana Lopez (ana@example.com)"),
    );
    const group = dialog().querySelector('[role="group"]')!; // the question names the role
    expect(document.getElementById(group.getAttribute("aria-labelledby")!)!.textContent).toBe(
      ROLE_ADMIN.confirmRemove("onboarding.specialist"),
    );

    await act(async () => {
      dialog().querySelectorAll<HTMLButtonElement>("ul button")[1]!.click(); // Cancel
    });
    await quiet();
    expect(document.activeElement).toBe(removeButton()); // back on Remove, not on the page

    await removeRole();
    await quiet();
    expect(document.activeElement).toBe(document.getElementById("role-admin-list"));
  });

  it("treats a role that is already gone as removed", async () => {
    await render();
    await manage("Ana Lopez");
    failNext = { status: 404, body: { code: "not_found" } };
    await removeRole();
    await quiet();

    expect(dialog().textContent).toContain(ROLE_ADMIN.removed("onboarding.specialist"));
  });

  it("sends one add for a double click while the first is still running", async () => {
    await render();
    await manage("Ben Ito");
    await chooseRole("g-lead");
    let release!: () => void;
    slowAdd = new Promise<void>((resolve) => {
      release = resolve;
    });

    await act(async () => {
      dialog().querySelector("form")!.requestSubmit();
    });
    await act(async () => {
      dialog().querySelector("form")!.requestSubmit();
    });
    release();
    await quiet();

    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });

  it("lets an administrator remove a role that is no longer active", async () => {
    assignments.push({ uid: "a-9", user_uid: "u-ben", group_uid: "g-gone", tenant_uid: "t-ps" });
    await render();
    await manage("Ben Ito");

    // The retired role is named (not shown as an id), marked, and never offered for giving.
    expect(dialog().querySelector("ul")!.textContent).toContain("onboarding.retired");
    expect(dialog().querySelector("ul")!.textContent).toContain(ROLE_ADMIN.inactive);
    expect(dialog().querySelector("ul")!.textContent).not.toContain("g-gone");
    const offered = [...dialog().querySelectorAll("select option")].map((o) => o.textContent);
    expect(offered).not.toContain("onboarding.retired");
    expect(calls.find((c) => c.url.includes("auth-groups"))!.url).not.toContain("is_active");
    await removeRole();
    await quiet();

    expect(calls.find((c) => c.method === "DELETE")!.url).toBe("/api/admin/access/user-groups/a-9");
    expect(dialog().textContent).toContain(ROLE_ADMIN.removed("onboarding.retired"));
  });

  it("does not send a role that was chosen but has been given since", async () => {
    await render();
    await manage("Ben Ito");
    await chooseRole("g-lead");
    // Someone else gives Ben that role while the choice is still in the list.
    assignments.push({ uid: "a-7", user_uid: "u-ben", group_uid: "g-lead", tenant_uid: "t-ps" });
    await act(async () => {
      await qc.invalidateQueries();
    });
    await quiet();
    await addRole();

    expect(calls.some((c) => c.method === "POST")).toBe(false); // no doomed request, no 409
    expect(dialog().textContent).toContain(ROLE_ADMIN.chooseRole);
  });

  it("says so when the person already has every role that can be given", async () => {
    assignments.push({ uid: "a-2", user_uid: "u-ana", group_uid: "g-lead", tenant_uid: "t-ps" });
    await render();
    await manage("Ana Lopez");

    expect(dialog().textContent).toContain(ROLE_ADMIN.nothingToAdd);
    expect(document.getElementById("role-admin-add")).toBeNull();
  });

  it("forgets the notice when the popup is closed and opened again", async () => {
    await render();
    await manage("Ben Ito");
    await addRole();
    expect(dialog().textContent).toContain(ROLE_ADMIN.chooseRole);

    await act(async () => {
      [...dialog().querySelectorAll("button")]
        .find((b) => b.textContent === ROLE_ADMIN.close)!
        .click();
    });
    await manage("Ben Ito");

    expect(dialog().textContent).not.toContain(ROLE_ADMIN.chooseRole);
  });

  it("says so when the person's roles cannot be loaded", async () => {
    await render();
    fetchFake.mockImplementationOnce(async () => json(503, { code: "x" }));
    await manage("Ben Ito");

    expect(dialog().textContent).toContain(ROLE_ADMIN.loadFailed);
  });
});
