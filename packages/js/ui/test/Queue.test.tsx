// Author: Mehzabeen Malik
//
// Behaviour of the work-queue components: Tabs, Toggletip, DataTable, Drawer, RadioList,
// SegmentedControl and FilterChip.

import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { placeToggletip } from "../src/Toggletip";
import {
  DataTable,
  Drawer,
  FilterChip,
  Pagination,
  ProgressBar,
  RadioList,
  SearchField,
  SegmentedControl,
  Tabs,
  Toggletip,
} from "../src";

function TabsHarness() {
  const [value, setValue] = useState("a");
  return (
    <Tabs
      label="Queue views"
      idPrefix="q"
      panelId="panel"
      value={value}
      onChange={setValue}
      items={[
        { id: "a", label: "My Queue", count: 8 },
        { id: "b", label: "All Onboarding", count: 12 },
        { id: "c", label: "Archived" },
      ]}
    />
  );
}

describe("Tabs", () => {
  it("has one tab stop and moves with the arrow keys", () => {
    render(<TabsHarness />);
    const first = screen.getByRole("tab", { name: /^My Queue\s+8$/ });
    expect(first.getAttribute("aria-selected")).toBe("true");
    expect(first.tabIndex).toBe(0);
    expect(screen.getByRole("tab", { name: "Archived" }).tabIndex).toBe(-1);
    fireEvent.keyDown(first, { key: "ArrowLeft" });
    const last = screen.getByRole("tab", { name: "Archived" });
    expect(last.getAttribute("aria-selected")).toBe("true");
    expect(document.activeElement).toBe(last);
    expect(last.getAttribute("aria-controls")).toBe("panel");
  });
});

describe("Toggletip", () => {
  it("shows its note on click and hides it on Escape", () => {
    render(<Toggletip text="Days with the current team." label="About Time in queue" />);
    const button = screen.getByRole("button", { name: "About Time in queue" });
    expect(screen.queryByText("Days with the current team.")).toBeNull();
    fireEvent.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    // The visible note is hidden from assistive tech (the live region reads it), so the button
    // must not point at it.
    expect(button.hasAttribute("aria-controls")).toBe(false);
    expect(screen.getByRole("status").textContent).toBe("Days with the current team.");
    expect(screen.getAllByText("Days with the current team.")).toHaveLength(2);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByText("Days with the current team.")).toBeNull();
    expect(document.activeElement).toBe(button);
  });
});

describe("DataTable", () => {
  const rows = [
    { id: "1", name: "Whitfield Cardiology" },
    { id: "2", name: "Reeves Family Medicine" },
  ];

  it("says how it is sorted and opens rows", () => {
    const onSort = vi.fn();
    const onToggle = vi.fn();
    render(
      <DataTable
        label="My Queue"
        rows={rows}
        rowKey={(r) => r.id}
        sort={{ key: "name", direction: "asc" }}
        onSort={onSort}
        columns={[
          { key: "name", header: "Practice", width: "1fr", sortable: true, cell: (r) => r.name },
          { key: "sla", header: "Status", width: "100px", sortable: true, cell: () => "On Track" },
        ]}
        expansion={{
          isExpanded: (r) => r.id === "1",
          onToggle,
          label: (r) => r.name,
          render: (r) => `Details for ${r.name}`,
        }}
      />,
    );
    expect(screen.getByRole("table", { name: "My Queue" })).toBeTruthy();
    const headers = screen.getAllByRole("columnheader");
    expect(headers.map((h) => h.getAttribute("aria-sort"))).toEqual([null, "ascending", "none"]);
    fireEvent.click(screen.getByRole("button", { name: /Status/ }));
    expect(onSort).toHaveBeenCalledWith("sla");
    expect(screen.getByText("Details for Whitfield Cardiology")).toBeTruthy();
    const open = screen.getByRole("button", { name: "Collapse Whitfield Cardiology" });
    expect(open.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Expand Reeves Family Medicine" }));
    expect(onToggle).toHaveBeenCalledWith(rows[1]);
  });

  it("an open row with a title shows the title and its action in place of its cells", () => {
    const rows = [{ id: "1", name: "Whitfield Cardiology" }];
    const onToggle = vi.fn();
    render(
      <DataTable
        label="My Queue"
        rows={rows}
        rowKey={(r) => r.id}
        columns={[{ key: "name", header: "Practice", width: "1fr", cell: (r) => `cell ${r.name}` }]}
        expansion={{
          isExpanded: () => true,
          onToggle,
          label: (r) => r.name,
          title: (r) => r.name,
          action: () => <button type="button">View Full Details</button>,
          render: (r) => `Details for ${r.name}`,
        }}
      />,
    );
    expect(screen.queryByText("cell Whitfield Cardiology")).toBeNull();
    expect(screen.getByText("Whitfield Cardiology")).toBeTruthy();
    expect(screen.getByRole("button", { name: "View Full Details" })).toBeTruthy();
    expect(screen.getByText("Details for Whitfield Cardiology")).toBeTruthy();
    // The header has two columns (the toggle and Practice): the open row's cells span them.
    const spans = screen.getAllByRole("cell").map((cell) => cell.getAttribute("aria-colspan"));
    expect(spans).toEqual(["1", null, "2"]);
    // The toggle names the row it opened.
    const toggle = screen.getByRole("button", { name: "Collapse Whitfield Cardiology" });
    const details = document.getElementById(toggle.getAttribute("aria-controls") ?? "");
    expect(details?.textContent).toBe("Details for Whitfield Cardiology");
    fireEvent.click(screen.getByRole("button", { name: "Collapse Whitfield Cardiology" }));
    expect(onToggle).toHaveBeenCalledWith(rows[0]);
  });

  it("takes the action cell behind a call to action out of the tab order", () => {
    render(
      <DataTable
        label="My Queue"
        rows={rows}
        rowKey={(r) => r.id}
        columns={[{ key: "name", header: "Practice", width: "1fr", cell: (r) => r.name }]}
        rowAction={(r) => <a href={`/cases/${r.id}`}>Open {r.name}</a>}
        rowOverlay={(r) => (r.id === "1" ? <button type="button">Start Onboarding</button> : null)}
      />,
    );
    const covered = screen.getByText("Open Whitfield Cardiology").closest('[role="cell"]');
    const plain = screen.getByText("Open Reeves Family Medicine").closest('[role="cell"]');
    expect(covered?.hasAttribute("inert")).toBe(true);
    expect(plain?.hasAttribute("inert")).toBe(false);
    expect(screen.getByRole("button", { name: "Start Onboarding" })).toBeTruthy();
  });
});

describe("Drawer", () => {
  it("is a dialog named by its title that closes from its button", () => {
    const onClose = vi.fn();
    render(
      <Drawer open onClose={onClose} title="Filters" description="My Queue · 8 cases">
        Body
      </Drawer>,
    );
    expect(screen.getByRole("dialog", { name: "Filters" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalled();
  });

  it("starts with focus on the title, not on the close button", () => {
    render(
      <Drawer open onClose={() => {}} title="Filters">
        Body
      </Drawer>,
    );
    expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Filters" }));
  });

  it("is the 372px sheet by default and the 607px sheet when wide", () => {
    const { container, rerender } = render(<Drawer open onClose={() => {}} title="Filters" />);
    const dialog = () => container.querySelector("dialog");
    expect(dialog()?.className).toContain("w-(--drawer-width)");
    rerender(<Drawer open size="wide" onClose={() => {}} title="Filters" />);
    expect(dialog()?.className).toContain("w-(--drawer-width-wide)");
    expect(dialog()?.className).not.toContain("w-(--drawer-width)");
  });

  it("stops the page behind from scrolling while it is open, and gives it back", () => {
    const { rerender, unmount } = render(
      <Drawer open={false} onClose={() => {}} title="Filters" />,
    );
    expect(document.documentElement.style.overflow).toBe("");
    rerender(<Drawer open onClose={() => {}} title="Filters" />);
    expect(document.documentElement.style.overflow).toBe("hidden");
    rerender(<Drawer open={false} onClose={() => {}} title="Filters" />);
    expect(document.documentElement.style.overflow).toBe("");
    rerender(<Drawer open onClose={() => {}} title="Filters" />);
    unmount();
    expect(document.documentElement.style.overflow).toBe("");
  });

  it("closes its dialog when it is removed while open", () => {
    const { unmount } = render(<Drawer open onClose={() => {}} title="Filters" />);
    const dialog = screen.getByRole("dialog", { name: "Filters" }) as HTMLDialogElement;
    const close = vi.fn();
    Object.defineProperty(dialog, "open", { value: true, configurable: true });
    dialog.close = close;
    unmount();
    expect(close).toHaveBeenCalled();
  });
});

describe("Pagination", () => {
  it("shows the page it went to when the typed page is out of range", () => {
    const onPageChange = vi.fn();
    render(
      <Pagination page={3} pageCount={3} onPageChange={onPageChange} summary="Showing 21-24" />,
    );
    const box = screen.getByRole("textbox", { name: "Page" }) as HTMLInputElement;
    fireEvent.change(box, { target: { value: "99" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onPageChange).toHaveBeenCalledWith(3);
    expect(box.value).toBe("3");
  });
});

describe("small controls", () => {
  it("RadioList reports the chosen value", () => {
    const onChange = vi.fn();
    render(
      <RadioList
        legend="Owner"
        name="owner"
        value=""
        onChange={onChange}
        options={[
          { value: "", label: "All owners", count: 3 },
          { value: "avery", label: "Avery Chen", count: 1 },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("radio", { name: /Avery Chen/ }));
    expect(onChange).toHaveBeenCalledWith("avery");
  });

  it("SegmentedControl marks the pressed option", () => {
    render(
      <SegmentedControl
        label="View as"
        value="cards"
        onChange={() => {}}
        options={[
          { value: "list", label: "List" },
          { value: "cards", label: "Cards" },
        ]}
      />,
    );
    expect(screen.getByRole("button", { name: "Cards" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("FilterChip says it removes the filter", () => {
    const onRemove = vi.fn();
    render(<FilterChip onRemove={onRemove}>Status: At Risk</FilterChip>);
    fireEvent.click(screen.getByRole("button", { name: "Remove filter: Status: At Risk" }));
    expect(onRemove).toHaveBeenCalled();
  });

  it("ProgressBar clamps and names its value", () => {
    render(<ProgressBar value={140} label="Credit progress" />);
    expect(
      screen.getByRole("progressbar", { name: "Credit progress" }).getAttribute("aria-valuenow"),
    ).toBe("100");
  });
});

describe("Toggletip placement", () => {
  const viewport = { width: 800, height: 600 };
  const note = { width: 280, height: 70 };
  const at = (top: number, left = 400) => ({ top, bottom: top + 20, left, width: 20 });

  it("goes under the button when it fits there", () => {
    expect(placeToggletip(at(100), note, viewport)).toEqual({ top: 128, left: 400 });
  });

  it("flips above the button when it would run past the bottom", () => {
    // The button ends at 580 of 600: under it the note would cover 588 to 658.
    expect(placeToggletip(at(560), note, viewport).top).toBe(560 - 8 - 70);
  });

  it("stays under when there is no room above either", () => {
    const short = { width: 800, height: 90 };
    expect(placeToggletip(at(40), note, short).top).toBe(68);
  });

  it("lines up with the button's left edge, or its right edge when there is no room to the right", () => {
    expect(placeToggletip(at(100, 300), note, viewport).left).toBe(300);
    // The button spans 600 to 620: its left edge leaves room for only 200 of the 280px note.
    expect(placeToggletip(at(100, 600), note, viewport).left).toBe(620 - 280);
  });

  it("is kept inside the sides of the viewport", () => {
    expect(placeToggletip(at(100, 0), note, viewport).left).toBe(8);
    expect(placeToggletip(at(100, 780), note, viewport).left).toBe(800 - 280 - 8);
  });
});

const visibleNote = () => document.querySelector("[aria-hidden='true'].fixed");

describe("Toggletip opens on click only", () => {
  it("does not open on hover, and a second click closes it and clears aria-expanded", () => {
    render(<Toggletip text="Note" />);
    const button = screen.getByRole("button", { name: "More information" });
    fireEvent.pointerOver(button);
    fireEvent.mouseEnter(button);
    expect(visibleNote()).toBeNull();
    fireEvent.click(button);
    expect(visibleNote()).toBeTruthy();
    expect(button.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(button);
    expect(visibleNote()).toBeNull();
    expect(button.getAttribute("aria-expanded")).toBe("false");
  });

  it("closes on Escape and on a click elsewhere", () => {
    render(<Toggletip text="Note" />);
    const button = screen.getByRole("button", { name: "More information" });
    fireEvent.click(button);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(visibleNote()).toBeNull();
    fireEvent.click(button);
    fireEvent.pointerDown(document.body);
    expect(visibleNote()).toBeNull();
  });
});

describe("SearchField state", () => {
  const stateOf = (input: HTMLElement) => input.closest("label")!.getAttribute("data-state");

  it("tells a click from a Tab, even on a field that already has keyboard focus", () => {
    render(<SearchField label="Search" />);
    const input = screen.getByRole("searchbox", { name: "Search" });
    expect(stateOf(input)).toBe("idle");
    fireEvent.focus(input);
    expect(stateOf(input)).toBe("focus");
    fireEvent.pointerDown(input);
    expect(stateOf(input)).toBe("active");
    fireEvent.blur(input);
    expect(stateOf(input)).toBe("idle");
  });

  it("counts typed text as filled when the field is not controlled", () => {
    render(<SearchField label="Search" onClear={() => {}} />);
    const input = screen.getByRole("searchbox", { name: "Search" });
    expect(input.closest("label")!.getAttribute("data-filled")).toBe("false");
    fireEvent.change(input, { target: { value: "reeves" } });
    expect(input.closest("label")!.getAttribute("data-filled")).toBe("true");
    expect(screen.getByRole("button", { name: "Clear search" })).toBeTruthy();
  });
});
