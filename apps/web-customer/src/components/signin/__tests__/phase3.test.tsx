import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DevLinkNote } from "../DevLinkNote";
import { meetsAllRules, PasswordRules } from "../PasswordRules";

describe("PasswordRules (2.8 / 3.8)", () => {
  it("ticks rules as they are met and says so to screen readers", () => {
    render(<PasswordRules id="r" password="abcdefghij1" />);
    expect(screen.getByText("At least 10 characters").textContent).toContain("met");
    expect(screen.getByText("One uppercase letter").textContent).toContain("not met");
    expect(screen.getByText("One number").textContent).toContain(", met");
  });

  it("shows a check only for the rules the password meets, live as it changes", () => {
    const metRules = () =>
      [...document.querySelectorAll("li[data-met]")].map((li) => li.textContent?.split(",")[0]);
    const { rerender } = render(<PasswordRules id="r" password="" />);
    expect(metRules()).toEqual([]);
    rerender(<PasswordRules id="r" password="Abc1" />);
    expect(metRules()).toEqual(["One uppercase letter", "One number"]);
    rerender(<PasswordRules id="r" password="Abcdefghij1!" />);
    expect(metRules()).toEqual([
      "At least 10 characters",
      "One uppercase letter",
      "One number",
      "One special character",
    ]);
    // Deleting the number takes its check away again.
    rerender(<PasswordRules id="r" password="Abcdefghijk!" />);
    expect(metRules()).not.toContain("One number");
  });

  it("keeps a rule the server rejected unmet", () => {
    render(<PasswordRules id="r" password="Abcdefghij1!" serverFailed={["special"]} />);
    expect(screen.getByText("One special character").textContent).toContain("not met");
  });

  it.each([
    ["Brand-new-Pass9", true],
    ["short1!A", false],
    ["alllowercase1!", false],
    ["NoNumbers!!!!", false],
    ["NoSpecial1234", false],
  ])("%s -> %s", (pw, ok) => {
    expect(meetsAllRules(pw)).toBe(ok);
  });
});

describe("DevLinkNote (local dev only)", () => {
  it("shows a same-origin link", () => {
    render(<DevLinkNote href={`${window.location.origin}/reset-password?token=abc`} />);
    expect(screen.getByRole("link").getAttribute("href")).toContain("/reset-password?token=abc");
  });

  it("never shows another origin or a bad URL", () => {
    const { container } = render(
      <>
        <DevLinkNote href="https://evil.example/reset-password?token=abc" />
        <DevLinkNote href="javascript:alert(1)" />
        <DevLinkNote href={null} />
      </>,
    );
    expect(container.querySelectorAll("a")).toHaveLength(0);
  });
});
