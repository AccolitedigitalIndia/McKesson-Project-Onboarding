import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TextWithTag } from "../TextWithTag";

// jsdom does no layout, so a box's height is stubbed: 20 characters to a line, 16px a line, the
// tag counting as 4 characters. Real line-breaking is checked in the browser.
function stubLayout() {
  return vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (
    this: HTMLElement,
  ) {
    const shown = this.querySelector("[aria-hidden]")?.textContent ?? "";
    const tag = this.querySelector("b") ? 4 : 0;
    const rows = Math.max(1, Math.ceil((shown.length + tag) / 20));
    return { width: 200, height: rows * 16, top: 0, left: 0, right: 200, bottom: 0 } as DOMRect;
  });
}

afterEach(() => vi.restoreAllMocks());

describe("TextWithTag", () => {
  it("shows the text and the tag after it", () => {
    render(<TextWithTag text="Awaiting credit decision" tag={<b>+4</b>} tagKey={4} />);
    expect(screen.getAllByText("Awaiting credit decision").length).toBeGreaterThan(0);
    expect(screen.getByText("+4")).toBeTruthy();
  });

  it("works without a tag", () => {
    render(<TextWithTag text="MDM account setup in progress" />);
    expect(screen.getAllByText("MDM account setup in progress").length).toBeGreaterThan(0);
  });

  it("keeps the full text for a screen reader and hides the cut copy from it", () => {
    stubLayout();
    const full = "Waiting for the customer to return the signed credit application and tax forms";
    const { container } = render(<TextWithTag text={full} lines={2} />);
    const hidden = container.querySelector("[aria-hidden='true']");
    const readable = container.querySelector(".sr-only");
    // What a screen reader reads is the whole sentence, never the "…" copy.
    expect(readable?.textContent).toBe(full);
    expect(hidden?.textContent).not.toBe(full);
    expect(hidden?.textContent?.endsWith("…")).toBe(true);
  });

  it("cuts a text that is too long to two lines, leaving room for the tag", () => {
    stubLayout();
    const full = "Waiting for the customer to return the signed credit application and tax forms";
    const { container } = render(<TextWithTag text={full} tag={<b>+2</b>} lines={2} />);
    const shown = container.querySelector("[aria-hidden='true']")?.textContent ?? "";
    expect(shown.endsWith("…")).toBe(true);
    // 2 lines of 20 characters, 4 of them the tag.
    expect(shown.length).toBeLessThanOrEqual(36);
    expect(shown.length).toBeGreaterThan(10);
    expect(screen.getByText("+2")).toBeTruthy();
  });

  it("leaves a text that fits alone", () => {
    stubLayout();
    const { container } = render(<TextWithTag text="On track" tag={<b>+1</b>} />);
    expect(container.querySelector("[aria-hidden='true']")?.textContent).toBe("On track");
  });
});
