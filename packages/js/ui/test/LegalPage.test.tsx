// Author: Mehzabeen Malik

import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { LegalEmbed, LegalPage, LegalSection, TextAnchor, UnauthFooter } from "../src";

function Page({ back = true }: { back?: boolean }) {
  return (
    <LegalPage
      logo={{ src: "/logo.svg", alt: "McKesson" }}
      back={back ? <TextAnchor href="/login">Back to sign in</TextAnchor> : undefined}
      title="Terms of Use"
      lastUpdated={{ label: "Last updated:", date: "May 12, 2023" }}
      footer={<UnauthFooter copyright="©2026 McKesson Corporation" links={[]} />}
    >
      <LegalSection heading="1.1. Introduction and Acceptance">
        <p>
          These Terms of Use govern <a href="https://www.mckesson.com/">www.mckesson.com</a>.
        </p>
        <p>
          <strong>Please read carefully.</strong>
        </p>
      </LegalSection>
      <LegalSection heading="1.2. Changes">
        <p>We may change these terms.</p>
      </LegalSection>
    </LegalPage>
  );
}

describe("LegalPage", () => {
  it("has the logo header, back link, title as the h1, date and footer", () => {
    render(<Page />);
    expect(screen.getByRole("banner").querySelector("img")?.getAttribute("alt")).toBe("McKesson");
    expect(screen.getByRole("link", { name: "Back to sign in" })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Terms of Use");
    const date = screen.getByText("Last updated:");
    expect(date.className).toContain("uppercase");
    expect(date.parentElement?.textContent).toBe("Last updated: May 12, 2023");
    expect(screen.getByRole("contentinfo").textContent).toContain("©2026 McKesson Corporation");
  });

  it("gives each section an h2 that names it, in order", () => {
    render(<Page />);
    const main = screen.getByRole("main");
    const headings = within(main).getAllByRole("heading", { level: 2 });
    expect(headings.map((h) => h.textContent)).toEqual([
      "1.1. Introduction and Acceptance",
      "1.2. Changes",
    ]);
    expect(within(main).getByRole("region", { name: "1.2. Changes" })).toBeTruthy();
  });

  it("styles plain links in the text: underlined, in the text colour", () => {
    render(<Page />);
    const section = screen.getByRole("region", { name: "1.1. Introduction and Acceptance" });
    expect(section.className).toContain("[&_a]:underline");
    expect(section.className).toContain("[&_a]:text-(--legal-link-fg)");
    expect(within(section).getByRole("link").getAttribute("href")).toBe(
      "https://www.mckesson.com/",
    );
  });

  it("leaves out the back link when there is none", () => {
    render(<Page back={false} />);
    expect(screen.queryByRole("link", { name: "Back to sign in" })).toBeNull();
  });
});

describe("LegalSection html", () => {
  it("renders sanitised HTML after the heading, in the section's paragraph spacing", () => {
    render(<LegalSection heading="2. Access" html="<p>One</p><ul><li>Two</li></ul>" />);
    const section = screen.getByRole("region", { name: "2. Access" });
    const wrapper = section.querySelector("div");
    expect(wrapper?.className).toBe("contents");
    expect(wrapper?.innerHTML).toBe("<p>One</p><ul><li>Two</li></ul>");
  });
});

describe("LegalEmbed", () => {
  it("shows the page in a titled, sandboxed frame the height of the token", () => {
    render(
      <LegalEmbed src="https://forms.example.com/request" title="Do Not Sell My Information" />,
    );
    const frame = screen.getByTitle("Do Not Sell My Information");
    expect(frame.tagName).toBe("IFRAME");
    expect(frame.getAttribute("src")).toBe("https://forms.example.com/request");
    expect(frame.getAttribute("sandbox")).toContain("allow-forms");
    expect(frame.getAttribute("sandbox")).not.toContain("allow-top-navigation");
    expect(frame.className).toContain("h-(--legal-embed-height)");
  });
});
