// Author: Mehzabeen Malik

import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { RadioCard, RadioCardGroup } from "../src";

function Harness({ errorText }: { errorText?: string }) {
  const [value, setValue] = useState<"passkey" | "password" | null>(null);
  return (
    <>
      <RadioCardGroup
        name="method"
        legend="How you'll sign in"
        value={value}
        onChange={setValue}
        errorText={errorText}
      >
        <RadioCard
          value="passkey"
          title="Passkey"
          tag="Recommended"
          description="Use your face, fingerprint, or a device PIN."
        />
        <RadioCard value="password" title="Password" description="Create a password." />
        <RadioCard value="sso" title="Single sign-on" disabled />
      </RadioCardGroup>
      <output data-testid="value">{value ?? ""}</output>
    </>
  );
}

describe("RadioCardGroup", () => {
  it("is a named group of radios, each named by its title and described by its tag and text", () => {
    render(<Harness />);
    expect(screen.getByRole("group", { name: "How you'll sign in" })).toBeTruthy();
    const passkey = screen.getByRole("radio", { name: "Passkey" });
    const describedBy = (passkey.getAttribute("aria-describedby") ?? "")
      .split(" ")
      .map((id) => document.getElementById(id)?.textContent);
    expect(describedBy).toEqual(["Recommended", "Use your face, fingerprint, or a device PIN."]);
    expect(passkey.getAttribute("name")).toBe("method");
  });

  it("selects a card when any part of it is clicked", () => {
    render(<Harness />);
    fireEvent.click(screen.getByText("Create a password."));
    expect(screen.getByTestId("value").textContent).toBe("password");
    const password = screen.getByRole("radio", { name: "Password" }) as HTMLInputElement;
    expect(password.checked).toBe(true);
    expect(password.closest("label")?.hasAttribute("data-checked")).toBe(true);
  });

  it("does not select a disabled card", () => {
    render(<Harness />);
    const sso = screen.getByRole("radio", { name: "Single sign-on" }) as HTMLInputElement;
    expect(sso.disabled).toBe(true);
    fireEvent.click(screen.getByText("Single sign-on"));
    expect(screen.getByTestId("value").textContent).toBe("");
  });

  it("announces the error text and links it to the group", () => {
    render(<Harness errorText="Choose how you'll sign in." />);
    const message = screen.getByRole("alert");
    expect(message.textContent).toBe("Choose how you'll sign in.");
    expect(screen.getByRole("group").getAttribute("aria-describedby")).toBe(message.id);
  });

  it("refuses to render outside a group", () => {
    expect(() => render(<RadioCard value="x" title="Orphan" />)).toThrow(/RadioCardGroup/);
  });
});
