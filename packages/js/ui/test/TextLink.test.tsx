// Author: Mehzabeen Malik

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { TextAnchor } from "../src";

describe("TextAnchor", () => {
  it("uses Shared Styles/M for primary (the default) and S for secondary", () => {
    render(
      <>
        <TextAnchor href="/a">Primary</TextAnchor>
        <TextAnchor href="/b" variant="secondary">
          Secondary
        </TextAnchor>
      </>,
    );
    const primary = screen.getByRole("link", { name: "Primary" });
    expect(primary.className).toContain("--link-primary-font-size");
    expect(primary.dataset.variant).toBe("primary");
    expect(screen.getByRole("link", { name: "Secondary" }).className).toContain(
      "--link-secondary-font-size",
    );
  });

  it("is not underlined on hover when standalone; inline links go Semibold on hover", () => {
    render(
      <>
        <TextAnchor href="/a">Help</TextAnchor>
        <TextAnchor href="/b" variant="inline">
          IT Support
        </TextAnchor>
      </>,
    );
    expect(screen.getByRole("link", { name: "Help" }).className).not.toMatch(/(^| |:)underline/);
    const inline = screen.getByRole("link", { name: "IT Support" }).className;
    expect(inline).toContain("underline");
    expect(inline).toContain("not-data-disabled:hover:font-semibold");
  });

  it("renders the chevron on the requested side", () => {
    render(
      <TextAnchor href="/back" chevron="left">
        Back to McKesson.com Home
      </TextAnchor>,
    );
    const link = screen.getByRole("link", { name: "Back to McKesson.com Home" });
    expect(link.firstElementChild?.getAttribute("data-chevron")).toBe("left");
  });

  it("drops the href, ignores clicks and is announced as disabled when disabled", () => {
    const onClick = vi.fn();
    render(
      <TextAnchor href="/a" disabled onClick={onClick}>
        Unavailable
      </TextAnchor>,
    );
    const link = screen.getByRole("link", { name: "Unavailable" });
    expect(link.hasAttribute("href")).toBe(false);
    expect(link.getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(link);
    expect(onClick).not.toHaveBeenCalled();
  });
});
