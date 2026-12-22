// Author: Mehzabeen Malik

import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SimpleDropdown } from "../src";

describe("SimpleDropdown", () => {
  it("is a button with its label, and passes what it is given to the button", () => {
    const onClick = vi.fn();
    render(
      <SimpleDropdown aria-expanded={false} onClick={onClick}>
        Sort by
      </SimpleDropdown>,
    );
    const button = screen.getByRole("button", { name: "Sort by" });
    expect(button.getAttribute("type")).toBe("button");
    expect(button.getAttribute("aria-expanded")).toBe("false");
    button.click();
    expect(onClick).toHaveBeenCalledOnce();
  });

  it("turns its chevron over while it is open", () => {
    const { container, rerender } = render(<SimpleDropdown>Sort by</SimpleDropdown>);
    const chevron = () => container.querySelector("button")!.lastElementChild!;
    expect(chevron().getAttribute("class")).not.toContain("rotate-180");
    rerender(<SimpleDropdown flipped>Sort by</SimpleDropdown>);
    expect(chevron().getAttribute("class")).toContain("rotate-180");
  });
});
