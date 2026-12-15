import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TextWithTag } from "../TextWithTag";

describe("TextWithTag", () => {
  it("shows the text and the tag after it", () => {
    render(<TextWithTag text="Awaiting credit decision" tag={<b>+4</b>} tagKey={4} />);
    expect(screen.getByText("Awaiting credit decision")).toBeTruthy();
    expect(screen.getByText("+4")).toBeTruthy();
  });

  it("works without a tag", () => {
    render(<TextWithTag text="MDM account setup in progress" />);
    expect(screen.getByText("MDM account setup in progress")).toBeTruthy();
  });
});
