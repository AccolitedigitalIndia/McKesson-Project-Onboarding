// Author: Mehzabeen Malik

import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import {
  Alert,
  Carousel,
  FieldError,
  GlanceTile,
  MilestoneColumn,
  Milestones,
  PageSection,
  ProgressCard,
  StatusBadge,
  StepList,
  TileEntries,
  TileEntry,
  TileContact,
  TileContacts,
  TileFooter,
  TilePerson,
  TileRecordLink,
  TileState,
  TileRow,
  TileRows,
} from "../src";

const STEPS = { done: "done", current: "Next", todo: "not started", blocked: "blocked" };

describe("PageSection", () => {
  it("is a region named by its title, with its description", () => {
    render(
      <PageSection title="Action items" description="What's happening right now.">
        <p>body</p>
      </PageSection>,
    );
    const section = screen.getByRole("region", { name: "Action items" });
    expect(within(section).getByRole("heading", { level: 2 }).textContent).toBe("Action items");
    expect(section.textContent).toContain("What's happening right now.");
  });
});

describe("Alert as an action item", () => {
  it("has a paused type and is not announced when it is page content", () => {
    const { container } = render(
      <Alert type="paused" size="l" live={false} title="Waiting on customer">
        Two resubmissions
      </Alert>,
    );
    const alert = container.querySelector('[data-type="paused"]')!;
    expect(alert.getAttribute("role")).toBeNull();
    expect(alert.textContent).toContain("Waiting on customer");
    // Large without actions: no empty action row.
    expect(alert.children).toHaveLength(1);
  });

  it("is still announced by default", () => {
    render(<Alert type="error">Something failed</Alert>);
    expect(screen.getByRole("alert").textContent).toContain("Something failed");
  });
});

describe("FieldError", () => {
  it("is an alert, and nothing without a message", () => {
    const { container, rerender } = render(<FieldError>Choose one.</FieldError>);
    expect(screen.getByRole("alert").textContent).toBe("Choose one.");
    rerender(<FieldError />);
    expect(container.innerHTML).toBe("");
  });
});

describe("Tile pieces for a person", () => {
  it("shows a state over its detail, and each way to reach them as a named link", () => {
    render(
      <ul>
        <GlanceTile
          title="Customer team"
          footer={
            <TileFooter>
              <button type="button">View full contact list</button>
            </TileFooter>
          }
        >
          <TileState label="Active" detail="Signed in 1 day ago" />
          <TileContacts>
            <TileContact href="tel:123-456-7890" icon={<svg />} label="Call Dr. Patel">
              123-456-7890
            </TileContact>
            <TileContact href="mailto:a@example.com" icon={<svg />} label="Email Dr. Patel">
              a@example.com
            </TileContact>
          </TileContacts>
        </GlanceTile>
      </ul>,
    );
    expect(screen.getByText("Active").nextElementSibling?.textContent).toBe("Signed in 1 day ago");
    const call = screen.getByRole("link", { name: "Call Dr. Patel" });
    expect(call.getAttribute("href")).toBe("tel:123-456-7890");
    expect(call.getAttribute("target")).toBeNull();
    expect(screen.getByRole("link", { name: "Email Dr. Patel" }).textContent).toBe("a@example.com");
    // The foot is a hairline, then its link.
    const foot = screen.getByRole("button", { name: "View full contact list" });
    expect(foot.previousElementSibling?.tagName).toBe("HR");
  });

  it("clips a tile's content unless the tile is fitted to it", () => {
    render(
      <ul>
        <GlanceTile title="Recent activity">
          <p>clipped</p>
        </GlanceTile>
        <GlanceTile title="Customer team" fit>
          <p>fitted</p>
        </GlanceTile>
      </ul>,
    );
    expect(screen.getByText("clipped").parentElement?.className).toContain("overflow-hidden");
    expect(screen.getByText("fitted").parentElement?.className).not.toContain("overflow-hidden");
  });

  it("links a record's number to where it opens, in a new tab", () => {
    render(
      <TileRows>
        <TileRow label="Opportunity">
          <TileRecordLink href="https://salesforce.example/OPP-1">OPP-1</TileRecordLink>
        </TileRow>
      </TileRows>,
    );
    const link = screen.getByRole("link", { name: /OPP-1/ });
    expect(link.getAttribute("href")).toBe("https://salesforce.example/OPP-1");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.querySelector("svg")).toBeTruthy();
  });

  it.each(["javascript:alert(1)", "http://salesforce.example/OPP-2"])(
    "shows an address that is not a secure web address as text, not a link (%s)",
    (href) => {
      render(
        <TileRows>
          <TileRow label="Opportunity">
            <TileRecordLink href={href}>OPP-2</TileRecordLink>
          </TileRow>
        </TileRows>,
      );
      expect(screen.queryByRole("link")).toBeNull();
      expect(screen.getByText("OPP-2")).toBeTruthy();
    },
  );

  it("shows a state alone when nothing more is known", () => {
    render(<TileState label="Not invited" />);
    expect(screen.getByText("Not invited").nextElementSibling).toBeNull();
  });
});

describe("Carousel", () => {
  const tiles = (
    <>
      <GlanceTile title="Customer team">
        <TilePerson name="Dr. Amit Patel" title="Physician owner" />
      </GlanceTile>
      <GlanceTile title="Salesforce records">
        <TileRows>
          <TileRow label="Opportunity">OPP-1</TileRow>
        </TileRows>
      </GlanceTile>
    </>
  );

  it("is a named list of tiles, each named by its title", () => {
    render(
      <Carousel label="At a glance" labels={{ previous: "Previous", next: "Next" }}>
        {tiles}
      </Carousel>,
    );
    const list = screen.getByRole("list", { name: "At a glance" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]?.getAttribute("aria-labelledby")).toBeTruthy();
    expect(within(items[0]!).getByText("AP")).toBeTruthy(); // initials without the title
    // Everything fits (no layout in jsdom): no track, no arrows.
    expect(screen.queryByRole("button", { name: "Next" })).toBeNull();
  });

  it("shows the track and arrows when the tiles overflow, and scrolls by a tile", () => {
    render(
      <Carousel label="At a glance" labels={{ previous: "Previous", next: "Next" }}>
        {tiles}
      </Carousel>,
    );
    const list = screen.getByRole("list", { name: "At a glance" });
    Object.defineProperties(list, {
      clientWidth: { value: 300, configurable: true },
      scrollWidth: { value: 900, configurable: true },
      scrollLeft: { value: 0, configurable: true, writable: true },
    });
    const scrollBy = vi.fn();
    list.scrollBy = scrollBy;
    fireEvent.scroll(list);
    const next = screen.getByRole("button", { name: "Next" });
    expect((screen.getByRole("button", { name: "Previous" }) as HTMLButtonElement).disabled).toBe(
      true,
    );
    fireEvent.click(next);
    expect(scrollBy).toHaveBeenCalledTimes(1);
    expect(list.getAttribute("tabindex")).toBe("0");
  });
});

describe("Tile entries", () => {
  it("say who, when and what", () => {
    render(
      <TileEntries>
        <TileEntry who="System" when="Dec 6, 7:59 AM">
          Invitation sent
        </TileEntry>
      </TileEntries>,
    );
    const entry = screen.getByRole("listitem");
    expect(entry.textContent).toContain("System");
    expect(entry.textContent).toContain("Dec 6, 7:59 AM");
    expect(entry.textContent).toContain("Invitation sent");
  });
});

describe("ProgressCard", () => {
  it("names its ring with the percent and status, and carries the reason", () => {
    render(
      <ul>
        <ProgressCard
          label="Credit & Underwriting"
          percent={36.4}
          tone="at_risk"
          status={<StatusBadge tone="at_risk">At Risk</StatusBadge>}
          statusLabel="At Risk"
          note="Awaiting credit decision"
        />
      </ul>,
    );
    const card = screen.getByRole("listitem");
    expect(card.getAttribute("data-tone")).toBe("at_risk");
    expect(screen.getByRole("img", { name: "Credit & Underwriting: 36%, At Risk" })).toBeTruthy();
    expect(card.textContent).toContain("Awaiting credit decision");
  });
});

describe("Milestones", () => {
  it("show each column's title, count and connected steps", () => {
    render(
      <Milestones>
        <MilestoneColumn title="Credit" count="1 / 3" status={<span>In progress</span>}>
          <StepList
            connected
            labels={STEPS}
            steps={[
              { label: "Customer intake complete", state: "done" },
              { label: "Credit documents received", state: "current" },
              { label: "Ready for credit review", state: "todo" },
            ]}
          />
        </MilestoneColumn>
      </Milestones>,
    );
    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("Credit");
    expect(screen.getByText("1 / 3")).toBeTruthy();
    const steps = screen.getAllByRole("listitem");
    expect(steps.map((s) => s.getAttribute("data-state"))).toEqual(["done", "current", "todo"]);
    expect(steps[1]?.textContent).toContain("· Next");
    expect(steps[0]?.textContent).toContain(", done");
  });
});
