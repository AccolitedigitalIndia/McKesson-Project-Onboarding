import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { StrictMode, act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { ACCESS_DENIED } from "../content/staffCopy";
import { queryClient } from "../lib/queryClient";
import { authProvider } from "../auth";
import { routeTree } from "../router";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The route of the Workflow Test Console: who may open it, what it says where it is switched off,
// and the nav entry. The console's own screens are tested in workflowConsole.test.tsx.
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
const staff = (roles: string[]) => ({
  status: "granted",
  roles,
  name: "Sam",
  email: "sam@example.com",
  tenants: [],
  is_super: false,
});

let container: HTMLDivElement;
let root: Root;
let roles: string[];
let consoleStatus: number;
let salesforceStatus: number | null;
const calls: string[] = [];

const fetchMock = vi.fn(async (url: string) => {
  calls.push(url);
  if (url === "/api/access") return json(200, staff(roles));
  if (url.startsWith("/wfr/salesforce-id") && salesforceStatus !== null)
    return json(salesforceStatus, { error: { message: "no session" } });
  if (url.startsWith("/wfr/")) {
    return consoleStatus === 200
      ? json(200, url.includes("/cases") || url.includes("/workflows") ? [] : {})
      : json(consoleStatus, { error: { message: "Not found", reference: "REF-4711" } });
  }
  return json(404, {});
});

beforeEach(() => {
  roles = ["admin"];
  consoleStatus = 200;
  salesforceStatus = null;
  calls.length = 0;
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("scrollTo", vi.fn());
  vi.spyOn(authProvider, "isAuthenticated").mockReturnValue(true);
  vi.spyOn(authProvider, "getUser").mockResolvedValue(null);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  queryClient.clear();
  fetchMock.mockClear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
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
  for (let i = 0; i < 6; i++)
    await act(async () => void (await new Promise((r) => setTimeout(r, 10))));
  return router;
}

const tabs = () => [...container.querySelectorAll('[role="tab"]')].map((t) => t.textContent);

describe("/internal/admin/console", () => {
  it.each([["admin"], ["system.wf_runner"]])("opens for staff holding %s", async (role) => {
    roles = [role];
    const router = await renderAt("/internal/admin/console");

    expect(router.state.location.pathname).toBe("/internal/admin/console");
    expect(container.textContent).toContain("Workflow Test Console");
    expect(tabs()).toEqual([
      "Read me",
      "Workflows",
      "Start an onboarding",
      "Inbox",
      "Outbox",
      "Action Register",
      "Configurator Engine",
    ]);
  });

  it("keeps the console's data under the signed-in person's key", async () => {
    await renderAt("/internal/admin/console");

    expect(queryClient.getQueryData(["wf-console", "sam@example.com", "workflows", false])).toEqual(
      [],
    );
    // Nothing is kept under a key of nobody, or of another person.
    expect(queryClient.getQueryData(["wf-console", "", "workflows", false])).toBeUndefined();
    expect(
      queryClient.getQueryData(["wf-console", "ana@example.com", "workflows", false]),
    ).toBeUndefined();
  });

  it("does not decide by role label: staff without the permission open the page and the BFF's 403 says no", async () => {
    roles = ["onboarding.specialist"];
    consoleStatus = 403;
    const router = await renderAt("/internal/admin/console");

    expect(router.state.location.pathname).toBe("/internal/admin/console");
    expect(container.textContent).toContain("may not use the Workflow Test Console");
    expect(container.textContent).not.toContain(ACCESS_DENIED.title);
    expect(tabs()).toEqual([]);
  });

  it("opens for staff the BFF admits even when no role label says so (system.wf_runner or a new role)", async () => {
    roles = ["some.new.role"];
    await renderAt("/internal/admin/console");
    expect(tabs()).toHaveLength(7);
  });

  it("names the right switches where the console is off", async () => {
    consoleStatus = 404;
    await renderAt("/internal/admin/console");
    expect(container.textContent).toContain("WORKER_CONSOLE_API=true");
    expect(container.textContent).not.toContain("WORKER_TEST_UI");
  });

  it("says the runner could not be reached for a 500, keeps the tabs and offers Try again", async () => {
    consoleStatus = 500;
    await renderAt("/internal/admin/console");
    expect(container.textContent).toContain("The runner could not be reached");
    expect(tabs()).toHaveLength(7);
    // One failure, one message: the Workflows tab does not repeat the banner above the tabs.
    expect(container.textContent!.split("Not found").length - 1).toBe(1);

    const before = calls.filter((c) => c.startsWith("/wfr/")).length;
    consoleStatus = 200;
    const retry = [...container.querySelectorAll("button")].find(
      (b) => b.textContent?.trim() === "Try again",
    )!;
    await act(async () => retry.click());
    await act(async () => void (await new Promise((r) => setTimeout(r, 20))));
    expect(calls.filter((c) => c.startsWith("/wfr/")).length).toBeGreaterThan(before);
    expect(container.textContent).not.toContain("The runner could not be reached");
  });

  it("sends the person to sign in when the Salesforce id check gets a 401 (no 'type one yourself')", async () => {
    salesforceStatus = 401;
    const router = await renderAt("/internal/admin/console");
    const start = [...container.querySelectorAll<HTMLElement>('[role="tab"]')].find(
      (t) => t.textContent === "Start an onboarding",
    )!;
    await act(async () => start.click());
    for (let i = 0; i < 6; i++)
      await act(async () => void (await new Promise((r) => setTimeout(r, 100))));

    expect(router.state.location.pathname).toBe("/login");
    expect(container.textContent).not.toContain("type one yourself");
  });

  it("survives React StrictMode: the probe is not deleted mid-fetch", async () => {
    const router = createRouter({
      routeTree,
      history: createMemoryHistory({ initialEntries: ["/internal/admin/console"] }),
    });
    await act(async () => {
      root.render(
        <StrictMode>
          <QueryClientProvider client={queryClient}>
            <RouterProvider router={router} />
          </QueryClientProvider>
        </StrictMode>,
      );
      await router.load();
    });
    for (let i = 0; i < 6; i++)
      await act(async () => void (await new Promise((r) => setTimeout(r, 10))));

    expect(tabs()).toHaveLength(7);
    expect(
      queryClient.getQueryCache().findAll({ queryKey: ["wf-console"] }).length,
    ).toBeGreaterThan(0);
  });

  it("sends the person to sign in again on a 401, and drops the console data", async () => {
    consoleStatus = 401;
    const router = await renderAt("/internal/admin/console");
    expect(router.state.location.pathname).toBe("/login");
    expect(queryClient.getQueryCache().findAll({ queryKey: ["wf-console"] })).toHaveLength(0);
  });

  it("is a tab pattern: one tab in the Tab order, panel labelled by it, arrow keys move", async () => {
    await renderAt("/internal/admin/console");
    const all = [...container.querySelectorAll<HTMLElement>('[role="tab"]')];
    expect(all.filter((t) => t.tabIndex === 0)).toHaveLength(1);
    const selected = all.find((t) => t.getAttribute("aria-selected") === "true")!;
    expect(selected.textContent).toBe("Workflows");
    const panel = container.querySelector('[role="tabpanel"]')!;
    expect(panel.getAttribute("aria-labelledby")).toBe(selected.id);
    expect(selected.getAttribute("aria-controls")).toBe(panel.id);
    // Only the selected tab points at a panel: the others have none in the page.
    expect(all.filter((t) => t.getAttribute("aria-controls") !== null)).toHaveLength(1);

    await act(async () => {
      selected.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
    });
    const now = container.querySelector('[role="tab"][aria-selected="true"]')!;
    expect(now.textContent).toBe("Start an onboarding");
    expect(document.activeElement).toBe(now);

    await act(async () => {
      now.dispatchEvent(new KeyboardEvent("keydown", { key: "Home", bubbles: true }));
    });
    expect(container.querySelector('[role="tab"][aria-selected="true"]')!.textContent).toBe(
      "Read me",
    );
  });

  it("says plainly that the console is not enabled where the BFF or the runner answers 404", async () => {
    consoleStatus = 404;
    await renderAt("/internal/admin/console");

    expect(container.textContent).toContain("not enabled in this environment");
    expect(tabs()).toEqual([]);
  });

  it("says so when the account is refused by the proxy (403)", async () => {
    consoleStatus = 403;
    await renderAt("/internal/admin/console");
    expect(container.textContent).toContain("may not use the Workflow Test Console");
    // the reference of the error envelope, for support to find the log line
    expect(container.textContent).toContain("Reference: REF-4711");
  });

  it("shows the reference of a 5xx answer too", async () => {
    consoleStatus = 500;
    await renderAt("/internal/admin/console");
    expect(container.textContent).toContain("could not be reached");
    expect(container.textContent).toContain("Reference: REF-4711");
  });

  it("opens the Action Register and the Configurator Engine as real tabs", async () => {
    await renderAt("/internal/admin/console");
    const open = async (name: string) => {
      const tab = [...container.querySelectorAll('[role="tab"]')].find(
        (t) => t.textContent === name,
      )!;
      await act(async () => (tab as HTMLElement).click());
      await act(async () => void (await new Promise((r) => setTimeout(r, 20))));
      return container.querySelector('[role="tabpanel"]')?.textContent ?? "";
    };

    expect(await open("Action Register")).not.toContain("Not built in this screen yet");
    expect(await open("Configurator Engine")).not.toContain("Not built in this screen yet");
    expect(calls.some((c) => c.startsWith("/wfr/configurator/workflows"))).toBe(true);
  });
});

describe("the top navigation", () => {
  /** The entries of the account menu (they are in the page only once the menu is open). */
  async function menuItems(): Promise<string[]> {
    vi.spyOn(authProvider, "getUser").mockResolvedValue({
      id: "u1",
      name: "Staff Person",
      email: "staff@mckesson.example",
    } as Awaited<ReturnType<typeof authProvider.getUser>>);
    await renderAt("/internal/dashboard");
    await act(async () => {}); // the header's account resolves
    const trigger = container.querySelector<HTMLElement>('[aria-haspopup="menu"]');
    expect(trigger).not.toBeNull();
    act(() => trigger?.click());
    return [...container.querySelectorAll('[role="menuitem"]')].map((i) => i.textContent ?? "");
  }

  it("hides the Test console link in a build that does not switch the console on", async () => {
    roles = ["admin"];
    expect(await menuItems()).not.toContain("Test console");
  });

  it("shows the Test console link only to staff who may open it", async () => {
    vi.stubEnv("VITE_WF_CONSOLE", "true");
    roles = ["admin"];
    expect(await menuItems()).toContain("Test console");

    act(() => root.unmount());
    container.remove();
    queryClient.clear();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    roles = ["onboarding.specialist"];
    expect(await menuItems()).not.toContain("Test console");
  });
});
