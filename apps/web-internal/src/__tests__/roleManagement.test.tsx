import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ROLE_ADMIN } from "../content/staffCopy";
import { RoleManagement } from "../components/app/RoleManagement";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The admin's role section: the real component and the real calls, with fetch replaced by a small
// fake of the three resources (staff, roles, assignments).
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

let container: HTMLDivElement;
let root: Root;
let assignments: { uid: string; user_uid: string; group_uid: string; tenant_uid: string }[];
let staff: unknown[];
let failNext: { status: number; body: unknown } | null;
const calls: { method: string; url: string; body?: unknown }[] = [];

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const fetchFake = vi.fn(async (url: string, init?: RequestInit) => {
  const method = init?.method ?? "GET";
  calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
  if (failNext && method !== "GET") {
    const failure = failNext;
    failNext = null;
    return json(failure.status, failure.body);
  }
  const path = url.split("?")[0]!;
  if (path === "/api/admin/access/users") return json(200, { items: staff, total: staff.length });
  if (path === "/api/admin/access/auth-groups") {
    return json(200, { items: [SPEC, LEAD, PRIMARY], total: 3 });
  }
  if (path === "/api/admin/access/user-groups" && method === "GET") {
    const uid = new URL(url, "http://x").searchParams.get("user_uid");
    const items = assignments.filter((a) => a.user_uid === uid);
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
  assignments = [{ uid: "a-1", user_uid: "u-ana", group_uid: "g-spec", tenant_uid: "t-ps" }];
  staff = [ANA, BEN];
  failNext = null;
  calls.length = 0;
  vi.stubGlobal("fetch", fetchFake);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  fetchFake.mockClear();
  vi.unstubAllGlobals();
});

// Lets the fake answer and React render what came back: query results reach the page a tick
// after the answer, and only an act() that ends flushes them.
async function quiet() {
  for (let i = 0; i < 8; i++) {
    await act(async () => {
      await new Promise((r) => setTimeout(r, 10));
    });
  }
}

async function render() {
  await act(async () => {
    root.render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <RoleManagement />
      </QueryClientProvider>,
    );
  });
  await quiet();
}

const settle = quiet;

async function choosePerson(uid: string) {
  const select = document.getElementById("role-admin-person") as HTMLSelectElement;
  await act(async () => {
    select.value = uid;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await settle();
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
    container.querySelectorAll("form")[0]!.requestSubmit();
  });
  await quiet();
}

const removeButton = () => container.querySelector<HTMLButtonElement>("ul button")!;

describe("the staff roles section", () => {
  it("lists the staff and asks for nobody's roles until a person is chosen", async () => {
    await render();

    const options = [...document.querySelectorAll("#role-admin-person option")].map(
      (o) => o.textContent,
    );
    expect(options).toEqual([
      ROLE_ADMIN.staffPlaceholder,
      "Ana Lopez (ana@example.com)",
      "Ben Ito (ben@example.com)",
    ]);
    expect(calls.some((c) => c.url.includes("user-groups"))).toBe(false);
  });

  it("shows a person's roles by name, with the role's own description", async () => {
    await render();
    await choosePerson("u-ana");

    expect(container.textContent).toContain(ROLE_ADMIN.rolesTitle("Ana Lopez (ana@example.com)"));
    expect(container.querySelector("ul")!.textContent).toContain("onboarding.specialist");
    expect(container.querySelector("ul")!.textContent).toContain("Onboarding Specialist");
    expect(calls.find((c) => c.url.includes("user-groups"))!.url).toContain("user_uid=u-ana");
  });

  it("offers only staff roles the person does not hold yet", async () => {
    await render();
    await choosePerson("u-ana");

    const offered = [...document.querySelectorAll("#role-admin-add option")].map(
      (o) => o.textContent,
    );
    expect(offered).toEqual([ROLE_ADMIN.addPlaceholder, "onboarding.team_lead"]); // not "primary", not the held one
  });

  it("adds the chosen role and shows it", async () => {
    await render();
    await choosePerson("u-ben");
    expect(container.textContent).toContain(ROLE_ADMIN.noRoles);

    await chooseRole("g-lead");
    await addRole();

    const post = calls.find((c) => c.method === "POST")!;
    expect(post.url).toBe("/api/admin/access/user-groups");
    expect(post.body).toEqual({ user_uid: "u-ben", group_uid: "g-lead" });
    expect(container.textContent).toContain(ROLE_ADMIN.added("onboarding.team_lead"));
    expect(container.querySelector("ul")!.textContent).toContain("onboarding.team_lead");
  });

  it("asks for a role first and sends nothing without one", async () => {
    await render();
    await choosePerson("u-ben");
    await addRole();

    expect(container.textContent).toContain(ROLE_ADMIN.chooseRole);
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("removes a role", async () => {
    await render();
    await choosePerson("u-ana");

    expect(removeButton().getAttribute("aria-label")).toBe(
      ROLE_ADMIN.removeLabel("onboarding.specialist", "Ana Lopez (ana@example.com)"),
    );
    await act(async () => {
      removeButton().click();
    });
    await quiet();

    expect(calls.find((c) => c.method === "DELETE")!.url).toBe("/api/admin/access/user-groups/a-1");
    expect(container.textContent).toContain(ROLE_ADMIN.removed("onboarding.specialist"));
    expect(container.textContent).toContain(ROLE_ADMIN.noRoles);
  });

  it.each([
    [409, "already_assigned", ROLE_ADMIN.errors.already_assigned],
    [422, "not_a_member", ROLE_ADMIN.errors.not_a_member],
    [422, "role_not_for_staff", ROLE_ADMIN.errors.role_not_for_staff],
    [403, "access_denied", ROLE_ADMIN.forbidden],
    [503, "x", ROLE_ADMIN.unavailable],
    [500, "internal_error", ROLE_ADMIN.failed],
  ])("says what went wrong for a %i %s answer to an add", async (status, code, text) => {
    await render();
    await choosePerson("u-ben");
    failNext = { status, body: { code, message: "<img src=x>" } };
    await chooseRole("g-lead");
    await addRole();

    expect(container.textContent).toContain(text);
    expect(container.innerHTML).not.toContain("<img"); // the service's own text is never shown
    expect(container.textContent).not.toContain(ROLE_ADMIN.added("onboarding.team_lead"));
  });

  it("treats a role that is already gone as removed", async () => {
    await render();
    await choosePerson("u-ana");
    failNext = { status: 404, body: { code: "not_found" } };
    await act(async () => {
      removeButton().click();
    });
    await quiet();

    expect(container.textContent).toContain(ROLE_ADMIN.removed("onboarding.specialist"));
  });

  it("filters the people by name or email and keeps the chosen one", async () => {
    await render();
    await choosePerson("u-ana");
    const filter = document.getElementById("role-admin-filter") as HTMLInputElement;
    await act(async () => {
      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
      set.call(filter, "ben@");
      filter.dispatchEvent(new Event("input", { bubbles: true }));
    });

    const options = [...document.querySelectorAll("#role-admin-person option")].map(
      (o) => o.textContent,
    );
    expect(options).toEqual([
      ROLE_ADMIN.staffPlaceholder,
      "Ana Lopez (ana@example.com)", // still chosen
      "Ben Ito (ben@example.com)",
    ]);
  });

  it("says so when there is nobody, and when the list cannot be loaded", async () => {
    staff = [];
    await render();
    expect(container.textContent).toContain(ROLE_ADMIN.noStaff);

    act(() => root.unmount());
    root = createRoot(container);
    fetchFake.mockImplementation(async () => json(403, { code: "x" }));
    await render();
    expect(container.textContent).toContain(ROLE_ADMIN.loadFailed);
  });

  it("never reads a staff row in another shape as a person", async () => {
    staff = [{ uid: 5, mail: "x" }];
    await render();

    expect(container.textContent).toContain(ROLE_ADMIN.loadFailed);
  });
});
