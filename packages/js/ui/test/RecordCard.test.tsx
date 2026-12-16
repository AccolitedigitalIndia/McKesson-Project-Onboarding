// Author: Mehzabeen Malik
//
// RecordCard: the cards view of a work queue. Fields two to a row, the action in the heading,
// the footer only when there is one.

import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CellText, RecordCard, RecordCardGrid } from "../src";

const fields = ["Priority", "SLA Status", "Go Live", "Blocker", "Next Action"].map((label) => ({
  key: label,
  label,
  value: `${label} value`,
}));

describe("RecordCard", () => {
  it("is a list of cards, each with its name, detail line and action", () => {
    render(
      <RecordCardGrid label="My Queue cases">
        <RecordCard
          title="Whitfield Cardiology"
          subtitle="Internal Medicine"
          action={<a href="/case">Open</a>}
          fields={fields}
        />
        <RecordCard title="Reeves Family Medicine" fields={[]} />
      </RecordCardGrid>,
    );
    const cards = within(screen.getByRole("list", { name: "My Queue cases" })).getAllByRole(
      "listitem",
    );
    expect(cards).toHaveLength(2);
    expect(within(cards[0]!).getByText("Whitfield Cardiology")).toBeTruthy();
    expect(within(cards[0]!).getByText("Internal Medicine")).toBeTruthy();
    expect(within(cards[0]!).getByRole("link", { name: "Open" })).toBeTruthy();
  });

  it("lays the fields out two to a row, in order, each a label with its value", () => {
    const { container } = render(<RecordCard as="div" title="Practice" fields={fields} />);
    const rows = [...container.querySelectorAll("dl > div")];
    expect(rows.map((r) => r.querySelectorAll("dt").length)).toEqual([2, 2, 1]);
    expect([...container.querySelectorAll("dt")].map((d) => d.textContent)).toEqual(
      fields.map((f) => f.label),
    );
    expect(screen.getByText("Go Live").nextElementSibling?.textContent).toBe("Go Live value");
  });

  it("has a footer only when given one", () => {
    const { rerender } = render(<RecordCard as="div" title="Practice" fields={fields} />);
    expect(screen.queryByRole("button")).toBeNull();
    rerender(
      <RecordCard as="div" title="Practice" fields={fields} footer={<button>Start</button>} />,
    );
    expect(screen.getByRole("button", { name: "Start" })).toBeTruthy();
  });
});

describe("CellText", () => {
  it("shows its icon before the text and keeps the hover title", () => {
    const Icon = ({ size }: { size?: number }) => <svg data-testid="icon" width={size} />;
    render(
      <CellText tone="danger" icon={Icon} title="Past due">
        Dec 4, 2026
      </CellText>,
    );
    const text = screen.getByTitle("Past due");
    expect(text.textContent).toBe("Dec 4, 2026");
    expect(text.firstElementChild).toBe(screen.getByTestId("icon"));
  });
});
