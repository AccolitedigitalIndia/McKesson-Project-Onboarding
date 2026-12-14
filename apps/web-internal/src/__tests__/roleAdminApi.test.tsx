import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { PAGE_LIMIT, useAssignments, useRoles } from "../lib/roleAdminApi";
import { PAGE_SIZES } from "../components/app/StaffRoleGrid";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The lists the popup and the grid depend on are read to the end, not cut at the first page.
const TOTAL = 150;
const role = (n: number) => ({
  uid: `r${n}`,
  group_name: `role.${n}`,
  role_type: "internal",
  description: null,
  is_active: true,
});
const assignment = (n: number) => ({
  uid: `a${n}`,
  user_uid: "u1",
  group_uid: `r${n}`,
  tenant_uid: "t",
});

let container: HTMLDivElement;
let root: Root;
let urls: string[];
let seen: { roles: number; assignments: number };

function Probe() {
  const roles = useRoles();
  const held = useAssignments("u1");
  seen.roles = roles.data?.items.length ?? 0;
  seen.assignments = held.data?.items.length ?? 0;
  return null;
}

beforeEach(() => {
  urls = [];
  seen = { roles: 0, assignments: 0 };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      urls.push(url);
      const params = new URLSearchParams(url.split("?")[1]);
      const offset = Number(params.get("offset") ?? 0);
      const limit = Number(params.get("limit"));
      const make = url.includes("user-groups") ? assignment : role;
      const items = Array.from({ length: TOTAL }, (_, i) => make(i + 1)).slice(
        offset,
        offset + limit,
      );
      return new Response(JSON.stringify({ items, total: TOTAL }), { status: 200 });
    }),
  );
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

describe("reading a list longer than one page", () => {
  it("follows the total for the roles and for one person's assignments", async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider
          client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
        >
          <Probe />
        </QueryClientProvider>,
      );
    });
    for (let i = 0; i < 8; i++)
      await act(async () => {
        await new Promise((r) => setTimeout(r, 10));
      });

    expect(seen).toEqual({ roles: TOTAL, assignments: TOTAL });
    expect(
      urls.filter((u) => u.includes("auth-groups")).map((u) => u.match(/offset=(\d+)/)![1]),
    ).toEqual(["0", String(PAGE_LIMIT)]);
  });

  it("keeps the biggest page of the grid within what one request may carry", () => {
    // The grid asks for every visible person's roles in one request: one user_uid each.
    expect(Math.max(...PAGE_SIZES)).toBeLessThanOrEqual(PAGE_LIMIT);
  });
});
