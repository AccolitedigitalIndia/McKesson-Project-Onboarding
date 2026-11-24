// Author: Mehzabeen Malik

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { TextAnchor } from "../src";

describe("TextAnchor", () => {
  it("uses Shared Styles/L for primary (the default) and M for secondary", () => {
    render(
      <>
        <TextAnchor href="/a">Primary</TextAnchor>
        <TextAnchor href="/b" variant="secondary">
          Secondary
        </TextAnchor>
      </>,
    );
    const primary = screen.getByRole("link", { name: "Primary" });
    expect(primary.className).toContain("type-body-l");
    expect(primary.dataset.variant).toBe("primary");
    expect(screen.getByRole("link", { name: "Secondary" }).className).toContain("type-body-m");
  });

  it("underlines on hover and active only while enabled", () => {
    render(<TextAnchor href="/a">Help</TextAnchor>);
    const className = screen.getByRole("link").className;
    expect(className).toContain("not-data-disabled:hover:underline");
    expect(className).toContain("not-data-disabled:active:underline");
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
