import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ROLE_ADMIN } from "../content/staffCopy";
import { ManageRolesDialog, type RolesState } from "../components/app/ManageRolesDialog";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The popup on its own, for the states the grid never lets it see: the list of roles still
// loading, or failed. It must not say "nothing to add" or show a role's id in those states.
const USER = { uid: "u1", email: "a@example.com", display_name: "Ann", status: "active" };
const HELD = [{ uid: "a1", user_uid: "u1", group_uid: "g-held", tenant_uid: "t" }];

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify({ items: HELD, total: 1 }), { status: 200 })),
  );
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  vi.useRealTimers();
  act(() => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

async function show(roles: RolesState) {
  await act(async () => {
    root.render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <ManageRolesDialog user={USER} roles={roles} onClose={() => {}} />
      </QueryClientProvider>,
    );
  });
  for (let i = 0; i < 5; i++)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10);
    });
  return document.querySelector("dialog")!;
}

describe("the manage roles popup before the list of roles is known", () => {
  it("shows a loading note, not an empty or id-only list, while the roles load", async () => {
    const dialog = await show({ status: "pending", items: [], retry: () => {} });
    expect(dialog.textContent).toContain(ROLE_ADMIN.loading);
    expect(dialog.textContent).not.toContain(ROLE_ADMIN.nothingToAdd);
    expect(dialog.textContent).not.toContain("g-held");
  });

  it("says it failed and offers a retry when the roles cannot be loaded", async () => {
    const retry = vi.fn();
    const dialog = await show({ status: "error", items: [], retry });
    expect(dialog.textContent).toContain(ROLE_ADMIN.loadFailed);
    expect(dialog.textContent).not.toContain(ROLE_ADMIN.nothingToAdd);
    expect(dialog.textContent).not.toContain("g-held");
    await act(async () => {
      [...dialog.querySelectorAll("button")]
        .find((b) => b.textContent === ROLE_ADMIN.retry)!
        .click();
    });
    expect(retry).toHaveBeenCalledTimes(1);
  });
});
