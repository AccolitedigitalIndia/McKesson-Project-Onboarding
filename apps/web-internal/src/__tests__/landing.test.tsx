import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { authProvider } from "../auth";
import { ADMIN_SETTINGS, NOT_FOUND, SIGN_OUT } from "../content/staffCopy";
import { currentRoleOf, landingFor, queueRolesOf } from "../features/queue/landing";
import { QUEUE_ROLES } from "../features/queue/roles";
import { queryClient } from "../lib/queryClient";
import { routeTree } from "../router";

// After sign-in everyone lands on the one dashboard address, which shows the dashboard of the role
// they work in (`current_role` of GET /api/access, as the real server sends it): no role is in an
// address.

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const access = (roles: string[], current_role: string | null = null) => ({
  status: "granted" as const,
  roles,
  name: "Staff Person",
  email: "staff@mckesson.example",
  tenants: [],
  is_super: false,
  current_role,
});

describe("where a role lands", () => {
  it.each(QUEUE_ROLES)("%s lands on the dashboard, which is its own", (role) => {
    expect(landingFor(access([role]))).toEqual({ to: "/internal/dashboard" });
    expect(currentRoleOf(access([role]))).toBe(role);
  });

  it("someone with several roles lands on the first in dashboard order", () => {
    const both = access(["mdm.specialist", "onboarding.team_lead"]);
    expect(queueRolesOf(both)).toEqual(["onboarding.team_lead", "mdm.specialist"]);
    expect(currentRoleOf(both)).toBe("onboarding.team_lead");
  });

  it("a Team Lead who is also a Specialist lands on the Team Lead dashboard", () => {
    const both = access(["onboarding.specialist", "onboarding.team_lead"]);
    expect(queueRolesOf(both)).toEqual(["onboarding.team_lead", "onboarding.specialist"]);
    expect(currentRoleOf(both)).toBe("onboarding.team_lead");
  });

  it("works in the role the server says, while it is still held", () => {
    const roles = ["onboarding.specialist", "onboarding.team_lead"];
    expect(currentRoleOf(access(roles, "onboarding.specialist"))).toBe("onboarding.specialist");
    // A role no longer held (an administrator took it away) falls back to the first in priority order.
    expect(currentRoleOf(access(["onboarding.team_lead"], "onboarding.specialist"))).toBe(
      "onboarding.team_lead",
    );
    expect(currentRoleOf(access(["portal.admin", "admin"]))).toBeNull();
  });

  it("an administrator with no dashboard role lands on Admin settings", () => {
    expect(landingFor(access(["portal.admin", "admin"]))).toEqual({ to: "/internal/admin" });
  });

  it("a role this app has no dashboard for gets the no-queue page", () => {
    expect(landingFor(access(["regulatory.specialist"]))).toEqual({ to: "/internal/dashboard" });
  });

  it("nobody has a dashboard until access is granted", () => {
    expect(queueRolesOf({ ...access(["mdm.specialist"]), status: "role_pending" })).toEqual([]);
  });
});

describe("dashboard routes", () => {
  let container: HTMLDivElement;
  let root: Root;
  let roles: string[] = [];

  beforeEach(() => {
    vi.spyOn(authProvider, "isAuthenticated").mockReturnValue(true);
    vi.stubGlobal("scrollTo", vi.fn());
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.startsWith("/api/access")) return Response.json(access(roles));
        return new Response("{}", { status: 503 }); // the queue itself is not under test
      }),
    );
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    queryClient.clear();
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  async function pathAfterOpening(path: string, held: string[]): Promise<string> {
    roles = held;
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
    return router.state.location.pathname;
  }

  it.each(QUEUE_ROLES)("sign-in as %s opens that role's dashboard", async (role) => {
    expect(await pathAfterOpening("/", [role])).toBe("/internal/dashboard");
  });

  it("the dashboard address stays as it is: no role is added to it", async () => {
    expect(await pathAfterOpening("/internal/dashboard", ["bd.sales_ae"])).toBe(
      "/internal/dashboard",
    );
  });

  it("an administrator is sent to Admin settings", async () => {
    expect(await pathAfterOpening("/", ["portal.admin", "admin"])).toBe("/internal/admin");
  });

  async function accountMenuAfterOpening(path: string, held: string[]): Promise<string[]> {
    vi.spyOn(authProvider, "getUser").mockResolvedValue({
      id: "u1",
      name: "Staff Person",
      email: "staff@mckesson.example",
    } as Awaited<ReturnType<typeof authProvider.getUser>>);
    await pathAfterOpening(path, held);
    await act(async () => {}); // the header's account resolves
    const trigger = container.querySelector<HTMLElement>('[aria-haspopup="menu"]');
    expect(trigger).not.toBeNull();
    act(() => trigger?.click());
    return [...container.querySelectorAll('[role="menuitem"]')].map((i) => i.textContent ?? "");
  }

  it.each(QUEUE_ROLES)("%s has no Admin settings link in the account menu", async (role) => {
    expect(await accountMenuAfterOpening("/", [role])).toEqual([SIGN_OUT]);
  });

  it("the administrator has the Admin settings link in the account menu", async () => {
    vi.stubEnv("VITE_WF_CONSOLE", "true");
    expect(await accountMenuAfterOpening("/", ["portal.admin", "admin"])).toEqual([
      ADMIN_SETTINGS.title,
      "Test console",
      SIGN_OUT,
    ]);
  });

  it("an old address that names a role goes to the dashboard, with no role in it", async () => {
    expect(await pathAfterOpening("/internal/dashboard/bd-sales-ae", ["bd.sales_ae"])).toBe(
      "/internal/dashboard",
    );
    expect(container.textContent).not.toContain(NOT_FOUND.title);
  });
});

describe("a 403 from the queue", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    vi.spyOn(authProvider, "isAuthenticated").mockReturnValue(true);
    vi.stubGlobal("scrollTo", vi.fn());
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    queryClient.clear();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  /** Opens the GPO dashboard with a queue that answers 403; `after` is what access says once
   * it is read again. Returns where the person ends up and how often each was asked. */
  async function open(after: string[]) {
    const calls = { access: 0, queue: 0 };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.startsWith("/api/access"))
          return Response.json(access(++calls.access === 1 ? ["gpo.specialist"] : after));
        if (url.startsWith("/api/queue")) {
          calls.queue++;
          return Response.json(
            {
              detail: "no_staff_record",
              error: { code: "forbidden", message: "", reference: "REF-1" },
            },
            { status: 403 },
          );
        }
        return new Response("{}", { status: 503 });
      }),
    );
    const router = createRouter({
      routeTree,
      history: createMemoryHistory({ initialEntries: ["/internal/dashboard"] }),
    });
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
        </QueryClientProvider>,
      );
      await router.load();
    });
    for (let i = 0; i < 5; i++)
      await act(async () => void (await new Promise((r) => setTimeout(r, 20))));
    return { path: router.state.location.pathname, calls };
  }

  it("stays on the dashboard with the reference when the role is still held", async () => {
    const { path, calls } = await open(["gpo.specialist"]);
    expect(path).toBe("/internal/dashboard");
    expect(container.textContent).toContain("REF-1");
    expect(calls.queue).toBe(1); // no loop: the queue is not asked again and again
    expect(calls.access).toBeLessThanOrEqual(2);
  });

  it("goes to the person's new landing when the role is gone", async () => {
    const { path, calls } = await open(["mdm.specialist"]);
    expect(path).toBe("/internal/dashboard");
    expect(calls.queue).toBe(2); // asked once more, for the role they now work in
  });
});
