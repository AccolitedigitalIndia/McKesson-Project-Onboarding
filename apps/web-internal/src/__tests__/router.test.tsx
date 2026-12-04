import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { ROLE_PENDING } from "../content/staffCopy";
import { queryClient } from "../lib/queryClient";
import { authProvider } from "../auth";
import { routeTree } from "../router";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;
const fetchMock = vi.fn(async () => new Response("{}", { status: 401 }));

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("scrollTo", vi.fn()); // jsdom has no scrolling
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  queryClient.clear();
  fetchMock.mockClear();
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
  return router;
}

describe("/role-pending", () => {
  it("renders without a session and without calling the API", async () => {
    // Not signed in: the BFF refused the sign-in of a staff member with no role.
    const router = await renderAt("/role-pending");

    expect(router.state.location.pathname).toBe("/role-pending");
    expect(container.textContent).toContain(ROLE_PENDING.title);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("ends the session when the visitor does hold one", async () => {
    vi.spyOn(authProvider, "isAuthenticated").mockReturnValue(true);
    const signOut = vi.spyOn(authProvider, "signOut").mockResolvedValue(undefined);
    await renderAt("/role-pending");

    const button = Array.from(container.querySelectorAll("button")).find(
      (b) => b.textContent === ROLE_PENDING.signOut,
    );
    expect(button).toBeDefined();
    act(() => button?.click());
    expect(signOut).toHaveBeenCalledTimes(1);
    vi.restoreAllMocks();
  });

  it("offers sign-in again as a plain link, not a logout call", async () => {
    await renderAt("/role-pending");

    const signOut = Array.from(container.querySelectorAll("a")).find(
      (a) => a.textContent === ROLE_PENDING.signOut,
    );
    expect(signOut?.getAttribute("href")).toMatch(/\/login$/);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
