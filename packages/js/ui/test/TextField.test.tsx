// Author: Mehzabeen Malik

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PasswordField, TextField } from "../src";

const icon = (input: HTMLElement) => input.parentElement?.querySelector("svg[data-icon]");

describe("TextField", () => {
  it("is labelled and described by its helper text", () => {
    render(<TextField id="first" label="First Name" helperText="Please provide your first name" />);
    const input = screen.getByLabelText("First Name");
    const helper = screen.getByText("Please provide your first name");
    expect(input.getAttribute("aria-describedby")).toBe(helper.id);
    expect(icon(input)).toBeNull();
  });

  it("shows the error in place of the helper text, with the error icon", () => {
    render(
      <TextField
        id="first"
        label="First Name"
        helperText="Helper"
        errorText="Enter your first name"
      />,
    );
    const input = screen.getByLabelText("First Name");
    expect(screen.queryByText("Helper")).toBeNull();
    expect(input.getAttribute("aria-invalid")).toBe("true");
    expect(input.getAttribute("aria-describedby")).toBe(screen.getByRole("alert").id);
    expect(icon(input)?.getAttribute("data-icon")).toBe("Error");
  });

  it("shows a check for a valid or successful entry", () => {
    render(
      <>
        <TextField id="a" label="Valid" status="valid" defaultValue="x" />
        <TextField id="b" label="Success" status="success" defaultValue="x" />
      </>,
    );
    expect(icon(screen.getByLabelText("Valid"))?.getAttribute("class")).toContain("--field-check)");
    expect(icon(screen.getByLabelText("Success"))?.getAttribute("class")).toContain(
      "--field-check-success",
    );
  });

  it("shows a lock when disabled", () => {
    render(<TextField id="a" label="Email" disabled />);
    const input = screen.getByLabelText("Email") as HTMLInputElement;
    expect(input.disabled).toBe(true);
    expect(icon(input)?.getAttribute("data-icon")).toBe("Lock");
  });
});

describe("PasswordField", () => {
  it("toggles between the visibility icons and input types", () => {
    render(
      <PasswordField
        id="pw"
        label="Password"
        showLabel="Show password"
        hideLabel="Hide password"
      />,
    );
    const input = screen.getByLabelText("Password") as HTMLInputElement;
    const toggle = screen.getByRole("button", { name: "Show password" });
    expect(input.type).toBe("password");
    expect(toggle.querySelector("svg")?.dataset.icon).toBe("VisibilityOff");
    fireEvent.click(toggle);
    expect(input.type).toBe("text");
    expect(
      screen.getByRole("button", { name: "Hide password" }).querySelector("svg")?.dataset.icon,
    ).toBe("Visibility");
  });

  it("shows a hidden password as Figma's large bullets, and plain text once shown", () => {
    render(
      <PasswordField
        id="pw"
        label="Password"
        showLabel="Show password"
        hideLabel="Hide password"
        className="extra"
      />,
    );
    const input = screen.getByLabelText("Password");
    expect(input.className).toContain("[-webkit-text-security:disc]");
    expect(input.className).toContain("not-placeholder-shown:text-(length:--field-mask-size)");
    expect(input.className).toContain("not-placeholder-shown:tracking-(--field-mask-tracking)");
    expect(input.className).toContain("extra");
    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(input.className).not.toContain("text-security");
    expect(input.className).toContain("extra");
  });
});
