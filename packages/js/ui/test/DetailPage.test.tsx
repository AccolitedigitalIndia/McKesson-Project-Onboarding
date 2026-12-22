// Author: Mehzabeen Malik
//
// The detail page's parts: what they say to assistive technology and how they mark state.

import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  Initials,
  Panel,
  SideNav,
  SideNavAccordion,
  SideNavAnchor,
  HomeStorageGlyph,
  SideNavPerson,
  SideNavSection,
  SideNavTitle,
  StepList,
} from "../src";

describe("SideNav", () => {
  it("is a named navigation with labelled groups and marks the current page", () => {
    render(
      <SideNav label="Case sections">
        <SideNavSection label="Case">
          <SideNavAnchor href="/o" active count={4} icon={HomeStorageGlyph}>
            Overview
          </SideNavAnchor>
          <SideNavAnchor href="/d" count={1} urgent>
            Data verification
          </SideNavAnchor>
          <SideNavAnchor href="/t" count={0}>
            Tasks
          </SideNavAnchor>
        </SideNavSection>
        <SideNavSection label="Functions">
          <SideNavAnchor href="/c" meta="Not ready">
            Credit
          </SideNavAnchor>
        </SideNavSection>
      </SideNav>,
    );
    const nav = screen.getByRole("navigation", { name: "Case sections" });
    const group = within(nav).getByRole("list", { name: "Case" });
    expect(within(group).getAllByRole("listitem")).toHaveLength(3);
    const overview = screen.getByRole("link", { name: /Overview/ });
    expect(overview.getAttribute("aria-current")).toBe("page");
    expect(
      screen.getByRole("link", { name: /Data verification/ }).getAttribute("aria-current"),
    ).toBe(null);
    expect(screen.getByText("1").getAttribute("data-urgent")).toBe("true");
    // The link's icon is drawn before its label; a plain count is a Number Badge.
    expect(overview.querySelector('[data-glyph="HomeStorage"]')).toBeTruthy();
    expect(screen.getByText("4").getAttribute("data-urgent")).toBeNull();
    // A count of nothing is not shown.
    expect(screen.getByRole("link", { name: "Tasks" }).textContent).toBe("Tasks");
    expect(screen.getByRole("link", { name: /Credit/ }).textContent).toContain("Not ready");
  });
});

describe("SideNavTitle", () => {
  it("is the page's heading over its eyebrow line", () => {
    render(<SideNavTitle title="Lakeshore Orthopedics" eyebrow="Case OB-10388" />);
    const title = screen.getByRole("heading", { level: 1 });
    expect(title.textContent).toBe("Lakeshore Orthopedics");
    expect(title.nextElementSibling?.textContent).toBe("Case OB-10388");
  });
});

describe("SideNavAccordion", () => {
  it("lists its people, and its title folds them away", () => {
    render(
      <SideNavAccordion
        title="Owners & contacts"
        footer={<button type="button">View all contacts</button>}
      >
        <SideNavPerson label="Owner" name="Tiffany Ritz" strong after={<span>You</span>} />
        <SideNavPerson label="Sales rep" name="Rachel Kim" />
        <SideNavPerson label="Primary contact" name="No contact" vacant />
      </SideNavAccordion>,
    );
    const toggle = screen.getByRole("button", { name: "Owners & contacts" });
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    const list = screen.getByRole("list", { name: "Owners & contacts" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows.map((r) => r.textContent)).toEqual([
      "TROwnerTiffany RitzYou",
      "RKSales repRachel Kim",
      "Primary contactNo contact", // nobody there: the circle is empty
    ]);
    // The fold holds the rows and the footer link.
    const fold = document.getElementById(toggle.getAttribute("aria-controls")!)!;
    expect(fold.contains(list)).toBe(true);
    expect(within(fold).getByRole("button", { name: "View all contacts" })).toBeTruthy();
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(fold.hidden).toBe(true);
    fireEvent.click(toggle);
    expect(fold.hidden).toBe(false);
  });

  it("can start closed", () => {
    render(
      <SideNavAccordion title="People" defaultOpen={false}>
        <SideNavPerson label="Owner" name="Tiffany Ritz" />
      </SideNavAccordion>,
    );
    expect(screen.getByRole("button", { name: "People" }).getAttribute("aria-expanded")).toBe(
      "false",
    );
  });
});

describe("Panel", () => {
  it("is a region named by its title", () => {
    render(
      <Panel title="Needs attention" count={2}>
        <p>body</p>
      </Panel>,
    );
    const panel = screen.getByRole("region", { name: "Needs attention" });
    expect(within(panel).getByRole("heading", { level: 2 }).textContent).toBe("Needs attention");
    expect(within(panel).getByText("2")).toBeTruthy();
  });
});

describe("StepList", () => {
  it("marks the next step in view and says the other states to screen readers", () => {
    render(
      <StepList
        labels={{ done: "done", current: "Next", todo: "not started", blocked: "blocked" }}
        steps={[
          { label: "Intake complete", state: "done" },
          { label: "Documents received", state: "current" },
          { label: "Decision", state: "blocked", note: "Declined" },
        ]}
      />,
    );
    const items = screen.getAllByRole("listitem");
    expect(items.map((i) => i.getAttribute("data-state"))).toEqual(["done", "current", "blocked"]);
    expect(items[0]?.textContent).toBe("Intake complete, done");
    expect(items[1]?.textContent).toContain("· Next");
    expect(items[2]?.textContent).toContain("Declined");
  });
});

describe("Initials", () => {
  it("uses the first and last name, without a title", () => {
    const { container } = render(
      <>
        <Initials name="Dr. Samuel Ortega" />
        <Initials name="Mary Jane Watson" />
        <Initials name="Cher" />
      </>,
    );
    expect([...container.querySelectorAll("span")].map((s) => s.textContent)).toEqual([
      "SO",
      "MW",
      "C",
    ]);
  });
});
