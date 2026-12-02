// Author: Mehzabeen Malik

import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { UnauthFooter } from "../src";

const LINKS = [
  { href: "https://example.com/do-not-sell", label: "Do Not Sell My Information" },
  { href: "https://example.com/privacy", label: "Privacy Notice" },
  { href: "https://example.com/terms", label: "Terms of Use" },
  { href: undefined, label: "Contact Us" },
];

describe("UnauthFooter", () => {
  it("shows the copyright, then the links in order inside a labelled nav", () => {
    render(<UnauthFooter copyright="©2026 McKesson Corporation" links={LINKS} />);
    const footer = screen.getByRole("contentinfo");
    expect(footer.firstElementChild?.textContent).toBe("©2026 McKesson Corporation");
    const nav = within(footer).getByRole("navigation", { name: "Help and legal" });
    const items = within(nav).getAllByRole("listitem");
    expect(items).toHaveLength(LINKS.length);
    // External links add a hidden "(opens in a new tab)" after the label.
    items.forEach((li, index) =>
      expect(li.textContent).toMatch(new RegExp(`^${LINKS[index]?.label}`)),
    );
    expect(within(nav).getAllByRole("list")[0]?.className).toContain("justify-between");
  });

  it("links the configured pages and shows an unset link as plain text", () => {
    render(<UnauthFooter copyright="©2026" links={LINKS} />);
    expect(screen.getByRole("link", { name: /Privacy Notice/ }).getAttribute("href")).toBe(
      "https://example.com/privacy",
    );
    expect(screen.queryByRole("link", { name: /Contact Us/ })).toBeNull();
    expect(screen.getByText("Contact Us").tagName).toBe("SPAN");
  });
});
