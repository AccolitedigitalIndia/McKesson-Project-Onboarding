import type { QueueCase, QueueStaffMember } from "@mckesson/api-types";
import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AssignOwnerDrawer } from "../CaseDialogs";
import { useUserActive } from "../../../hooks/useUserActive";
import { DetailsLink, PrimaryAction } from "../CaseActions";
import { QueueToolbar } from "../QueueToolbar";
import { HealthBadge } from "../columns";

// The assign-owner drawer forgets an abandoned choice, and the toolbar never applies a search
// that was still waiting when the list changed.

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

/** Renders `ui` inside a router that knows the case route, so its links get their address. */
async function renderInRouter(ui: ReactNode) {
  const rootRoute = createRootRoute();
  const routeTree = rootRoute.addChildren([
    createRoute({ getParentRoute: () => rootRoute, path: "/", component: () => ui }),
    createRoute({ getParentRoute: () => rootRoute, path: "/internal/cases/$caseId" }),
  ]);
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  // The untyped test router stands in for the app's registered one.
  let view!: ReturnType<typeof render>;
  await act(async () => {
    view = render(<RouterProvider router={router as never} />);
    await router.load();
  });
  return view;
}

const assignees: QueueStaffMember[] = [
  { id: "sam", name: "Sam Specialist", openCases: 3 },
  { id: "avery", name: "Avery Chen", openCases: 1 },
];
const theCase = {
  id: "c1",
  practice: "Whitfield",
  owner: { id: "sam", name: "Sam Specialist" },
  assigneeIds: ["sam", "avery"],
};

function checked(): string | undefined {
  return document.querySelector<HTMLInputElement>('input[type="radio"]:checked')?.value;
}

describe("AssignOwnerDrawer", () => {
  it("starts again from the case's owner after the drawer was closed", () => {
    const drawer = (c: typeof theCase | null) => (
      <AssignOwnerDrawer
        c={c as QueueCase | null}
        assignees={assignees}
        busy={false}
        onAssign={() => {}}
        onClose={() => {}}
      />
    );
    const view = render(drawer(theCase));
    expect(checked()).toBe("sam");
    fireEvent.click(document.querySelector('input[value="avery"]')!);
    expect(checked()).toBe("avery");
    view.rerender(drawer(null)); // Cancel: the page closes the drawer
    view.rerender(drawer(theCase)); // the same case again
    expect(checked()).toBe("sam");
  });

  it("offers only the people the server allows for the case", () => {
    render(
      <AssignOwnerDrawer
        c={{ ...theCase, assigneeIds: ["sam"] } as QueueCase}
        assignees={assignees}
        busy={false}
        onAssign={() => {}}
        onClose={() => {}}
      />,
    );
    const offered = [...document.querySelectorAll<HTMLInputElement>('input[type="radio"]')];
    expect(offered.map((radio) => radio.value)).toEqual(["sam"]);
  });

  it("says so when nobody can take the case, and shows why a save failed", () => {
    render(
      <AssignOwnerDrawer
        c={{ ...theCase, assigneeIds: [] as string[] } as QueueCase}
        assignees={assignees}
        busy={false}
        error="The owner wasn't changed. Try again."
        onAssign={() => {}}
        onClose={() => {}}
      />,
    );
    expect(document.querySelectorAll('input[type="radio"]')).toHaveLength(0);
    expect(screen.getByText("No specialist is available for this case.")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toContain("The owner wasn't changed");
  });
});

describe("QueueToolbar search", () => {
  function toolbar(props: { search: string; resetKey: string; onSearch: (q: string) => void }) {
    return (
      <QueueToolbar
        filters={{}}
        view="list"
        ageLabel="Tenure"
        showingArchived={false}
        canFilter
        onOpenFilters={() => {}}
        onView={() => {}}
        onRemove={() => {}}
        onLeaveArchive={() => {}}
        onClear={() => {}}
        {...props}
      />
    );
  }
  const type = (text: string) =>
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: text } });

  it("applies what was typed 250ms after the last key", () => {
    vi.useFakeTimers();
    const onSearch = vi.fn();
    render(toolbar({ search: "", resetKey: "a", onSearch }));
    type("whit");
    act(() => void vi.advanceTimersByTime(250));
    expect(onSearch).toHaveBeenCalledExactlyOnceWith("whit");
  });

  it("does not overwrite what was typed while its own search was being applied", () => {
    vi.useFakeTimers();
    const onSearch = vi.fn();
    const view = render(toolbar({ search: "", resetKey: "a", onSearch }));
    type("ab");
    act(() => void vi.advanceTimersByTime(250)); // "ab" is sent
    type("abc"); // typed before the applied search comes back
    view.rerender(toolbar({ search: "ab", resetKey: "a", onSearch })); // the echo of "ab"
    expect((screen.getByRole("searchbox") as HTMLInputElement).value).toBe("abc");
    act(() => void vi.advanceTimersByTime(250));
    expect(onSearch).toHaveBeenLastCalledWith("abc");
  });

  it("drops a waiting search when the list changes from outside", () => {
    vi.useFakeTimers();
    const onSearch = vi.fn();
    const view = render(toolbar({ search: "", resetKey: "my_queue:0", onSearch }));
    type("whit");
    // Another tab, or Clear all with nothing applied: the applied search is still "".
    view.rerender(toolbar({ search: "", resetKey: "all_onboarding:1", onSearch }));
    act(() => void vi.advanceTimersByTime(1000));
    expect(onSearch).not.toHaveBeenCalled();
    expect((screen.getByRole("searchbox") as HTMLInputElement).value).toBe("");
  });
});

describe("useUserActive", () => {
  it("goes idle after the window with no use, and active again on use", () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useUserActive(60_000));
    expect(result.current).toBe(true);
    act(() => void vi.advanceTimersByTime(59_000));
    act(() => void fireEvent.keyDown(document.body, { key: "a" })); // use restarts the window
    act(() => void vi.advanceTimersByTime(59_000));
    expect(result.current).toBe(true);
    act(() => void vi.advanceTimersByTime(1_000));
    expect(result.current).toBe(false);
    act(() => void fireEvent.pointerDown(document.body));
    expect(result.current).toBe(true);
  });
});

describe("Review & Release", () => {
  const aCase = (over: Partial<QueueCase>) =>
    ({ id: "c1", practice: "Whitfield", status: "in_progress", actions: [], ...over }) as QueueCase;

  it("takes Sales to the case to review it: nothing is released from the dashboard", async () => {
    const c = aCase({ status: "ready_for_review", actions: ["release"] });
    await renderInRouter(<PrimaryAction c={c} />);
    expect(screen.getByRole("link", { name: "Review & Release" }).getAttribute("href")).toBe(
      "/internal/cases/c1",
    );
    expect(screen.queryByRole("button", { name: "Start Onboarding" })).toBeNull();
  });

  it("stands in for the details link on a case to release, and not on any other", async () => {
    const c = aCase({ status: "ready_for_review", actions: ["release"] });
    const view = await renderInRouter(<DetailsLink c={c} label="full" />);
    expect(screen.getAllByRole("link").map((a) => a.textContent)).toEqual(["Review & Release"]);
    view.unmount();
    await renderInRouter(<DetailsLink c={aCase({})} label="full" />);
    expect(screen.getAllByRole("link").map((a) => a.textContent)).toEqual(["View Full Details"]);
  });

  it("is offered while enrichment differences are open: they are shown, not blocking", async () => {
    const c = aCase({ status: "ready_for_review", actions: ["release"], releaseIssueCount: 2 });
    await renderInRouter(<PrimaryAction c={c} />);
    expect(screen.getByRole("link", { name: "Review & Release" })).toBeTruthy();
  });

  it("is not offered on a case with nothing to release", () => {
    const { container } = render(<PrimaryAction c={aCase({ status: "in_progress" })} />);
    expect(container.textContent).toBe("");
  });
});

describe("Status badge", () => {
  it("says SLA paused instead of a lateness when the clock is paused", () => {
    const c = { status: "credit_info_requested", health: "on_track", slaPaused: true } as QueueCase;
    render(<HealthBadge c={c} />);
    expect(screen.getByText("SLA paused")).toBeTruthy();
    expect(screen.queryByText("On Track")).toBeNull();
  });
});
