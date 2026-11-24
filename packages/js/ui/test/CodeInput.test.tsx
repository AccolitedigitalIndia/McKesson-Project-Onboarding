// Author: Mehzabeen Malik

import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { CodeInput } from "../src";

function Harness({ initial = "" }: { initial?: string }) {
  const [value, setValue] = useState(initial);
  return (
    <>
      <CodeInput
        value={value}
        onChange={setValue}
        label="6-digit verification code"
        digitLabel={(n) => `Digit ${n} of 6`}
      />
      <output data-testid="value">{value}</output>
    </>
  );
}

const digit = (n: number) => screen.getByLabelText(`Digit ${n} of 6`) as HTMLInputElement;

describe("CodeInput", () => {
  it("names the group and every box for screen readers", () => {
    render(<Harness />);
    expect(screen.getByRole("group", { name: "6-digit verification code" })).toBeTruthy();
    for (let n = 1; n <= 6; n++) expect(digit(n)).toBeTruthy();
    expect(digit(1).getAttribute("autocomplete")).toBe("one-time-code");
    expect(digit(1).getAttribute("inputmode")).toBe("numeric");
  });

  it("typing a digit moves to the next box", () => {
    render(<Harness />);
    fireEvent.change(digit(1), { target: { value: "4" } });
    expect(screen.getByTestId("value").textContent).toBe("4");
    expect(document.activeElement).toBe(digit(2));
  });

  it("pasting a whole code fills every box and ignores non-digits", () => {
    render(<Harness />);
    fireEvent.paste(digit(1), { clipboardData: { getData: () => "48 29-13" } });
    expect(screen.getByTestId("value").textContent).toBe("482913");
    expect(digit(6).value).toBe("3");
  });

  it("rejects letters", () => {
    render(<Harness />);
    fireEvent.change(digit(1), { target: { value: "a" } });
    expect(screen.getByTestId("value").textContent).toBe("");
  });

  it("backspace on an empty box removes the previous digit", () => {
    render(<Harness initial="48" />);
    digit(3).focus();
    fireEvent.keyDown(digit(3), { key: "Backspace" });
    expect(screen.getByTestId("value").textContent).toBe("4");
    expect(document.activeElement).toBe(digit(2));
  });
});

describe("CodeInput editing", () => {
  it("correcting a middle digit keeps the digits after it", () => {
    render(<Harness initial="123456" />);
    fireEvent.change(digit(2), { target: { value: "9" } });
    expect(screen.getByTestId("value").textContent).toBe("193456");
  });

  it("backspace on a filled box removes only that digit", () => {
    render(<Harness initial="123456" />);
    digit(3).focus();
    fireEvent.keyDown(digit(3), { key: "Backspace" });
    expect(screen.getByTestId("value").textContent).toBe("12456");
  });
});
