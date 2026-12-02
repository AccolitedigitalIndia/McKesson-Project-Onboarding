// Author: Mehzabeen Malik

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Button, ButtonAnchor } from "../src";

describe("Button", () => {
  it("is a primary, type=button <button> by default", () => {
    render(<Button>Continue</Button>);
    const button = screen.getByRole("button", { name: "Continue" });
    expect(button.getAttribute("type")).toBe("button");
    expect(button.dataset.variant).toBe("primary");
    expect(button.className).toContain("bg-(--button-primary-bg)");
    expect(button.className).toContain("min-h-(--button-md-height)");
  });

  it("keeps an explicit submit type", () => {
    render(<Button type="submit">Save</Button>);
    expect(screen.getByRole("button").getAttribute("type")).toBe("submit");
  });

  it("uses the outlined colors for secondary and the 32px size for tertiary", () => {
    render(
      <>
        <Button variant="secondary">Secondary</Button>
        <Button variant="tertiary">Tertiary</Button>
      </>,
    );
    const secondary = screen.getByRole("button", { name: "Secondary" });
    expect(secondary.className).toContain("inset-ring-(--button-secondary-border)");
    expect(secondary.className).toContain("min-h-(--button-md-height)");
    const tertiary = screen.getByRole("button", { name: "Tertiary" });
    expect(tertiary.className).toContain("bg-(--button-primary-bg)");
    expect(tertiary.className).toContain("min-h-(--button-sm-height)");
  });

  it("puts the chevron before or after the label, hidden from assistive tech", () => {
    render(
      <>
        <Button chevron="left">Back</Button>
        <Button chevron="right">Next</Button>
      </>,
    );
    const back = screen.getByRole("button", { name: "Back" });
    expect(back.firstElementChild?.getAttribute("data-chevron")).toBe("left");
    expect(back.firstElementChild?.getAttribute("aria-hidden")).toBe("true");
    const next = screen.getByRole("button", { name: "Next" });
    expect(next.lastElementChild?.getAttribute("data-chevron")).toBe("right");
  });

  it("does not fire clicks when disabled and marks itself for the disabled styles", () => {
    const onClick = vi.fn();
    render(
      <Button disabled onClick={onClick}>
        Submit
      </Button>,
    );
    const button = screen.getByRole("button", { name: "Submit" });
    fireEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
    expect(button).toHaveProperty("disabled", true);
    expect(button.hasAttribute("data-disabled")).toBe(true);
  });

  it("appends a caller's className", () => {
    render(<Button className="w-full">Wide</Button>);
    expect(screen.getByRole("button").className).toMatch(/ w-full$/);
  });
});

describe("ButtonAnchor", () => {
  it("is a link with the button styles", () => {
    render(
      <ButtonAnchor href="https://www.mckesson.com" variant="secondary" chevron="right">
        McKesson.com
      </ButtonAnchor>,
    );
    // External: opens in a new tab and says so to screen readers.
    const link = screen.getByRole("link", { name: "McKesson.com (opens in a new tab)" });
    expect(link.getAttribute("href")).toBe("https://www.mckesson.com");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(link.className).toContain("inset-ring-(--button-secondary-border)");
  });

  it("shows an unconfigured destination as unavailable, with the note", () => {
    render(
      <ButtonAnchor href={undefined} unavailableHint="This link isn't available yet." fullWidth>
        Contact support
      </ButtonAnchor>,
    );
    const link = screen.getByRole("link", { name: "Contact support" });
    expect(link.hasAttribute("href")).toBe(false);
    expect(link.getAttribute("aria-disabled")).toBe("true");
    expect(link.getAttribute("aria-describedby")).toBe(
      screen.getByText("This link isn't available yet.").id,
    );
    expect(link.className).toContain("w-full");
  });

  it("styles a busy (aria-disabled) button as disabled but keeps it focusable", () => {
    render(<Button aria-disabled="true">Verifying…</Button>);
    const button = screen.getByRole("button", { name: "Verifying…" });
    expect(button.hasAttribute("disabled")).toBe(false);
    expect(button.dataset.disabled).toBe("");
  });

  it("drops the href, ignores clicks and is announced as disabled when disabled", () => {
    const onClick = vi.fn();
    render(
      <ButtonAnchor href="/next" disabled onClick={onClick}>
        Next
      </ButtonAnchor>,
    );
    const link = screen.getByRole("link", { name: "Next" });
    expect(link.hasAttribute("href")).toBe(false);
    expect(link.getAttribute("aria-disabled")).toBe("true");
    expect(link.hasAttribute("data-disabled")).toBe(true);
    fireEvent.click(link);
    expect(onClick).not.toHaveBeenCalled();
  });
});
