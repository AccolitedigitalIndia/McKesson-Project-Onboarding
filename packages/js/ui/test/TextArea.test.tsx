// Author: Mehzabeen Malik

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TextArea } from "../src";

describe("TextArea", () => {
  it("is a labelled multi-line field described by its helper text", () => {
    render(<TextArea id="note" label="Handoff note" helperText="Required and permanent" />);
    const box = screen.getByLabelText("Handoff note");
    expect(box.tagName).toBe("TEXTAREA");
    expect(box.getAttribute("aria-describedby")).toBe(screen.getByText(/permanent/).id);
    fireEvent.change(box, { target: { value: "line one\nline two" } });
    expect((box as HTMLTextAreaElement).value).toBe("line one\nline two");
  });

  it("shows the error in place of the helper text", () => {
    render(<TextArea id="note" label="Reason" helperText="Help" errorText="Required" />);
    const box = screen.getByLabelText("Reason");
    expect(box.getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByRole("alert").textContent).toBe("Required");
    expect(screen.queryByText("Help")).toBeNull();
  });
});
