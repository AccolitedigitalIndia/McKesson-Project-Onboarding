import type { QueueCase, QueueStaffMember } from "@onboard/api-types";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AssignOwnerDrawer } from "../CaseDialogs";
import { QueueToolbar } from "../QueueToolbar";

// The assign-owner drawer forgets an abandoned choice, and the toolbar never applies a search
// that was still waiting when the list changed.

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const assignees: QueueStaffMember[] = [
  { id: "sam", name: "Sam Specialist", openCases: 3 },
  { id: "avery", name: "Avery Chen", openCases: 1 },
];
const theCase = { id: "c1", practice: "Whitfield", owner: { id: "sam", name: "Sam Specialist" } };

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
});

describe("QueueToolbar search", () => {
  function toolbar(props: { search: string; resetKey: string; onSearch: (q: string) => void }) {
    return (
      <QueueToolbar
        filters={{}}
        view="list"
        ageLabel="Queue Time"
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
