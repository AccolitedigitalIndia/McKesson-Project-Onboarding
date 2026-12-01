// Author: Mehzabeen Malik

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { RequirementList } from "../src";

const ITEMS = [
  { id: "length", label: "At least 10 characters", met: true },
  { id: "upper", label: "One uppercase letter", met: false },
];

describe("RequirementList", () => {
  it("draws a check for a met item and a bullet for the rest, in the same slot", () => {
    render(
      <RequirementList
        title="Password must include"
        items={ITEMS}
        metLabel="met"
        notMetLabel="not met"
      />,
    );
    const [met, unmet] = screen.getAllByRole("listitem");
    expect(met!.hasAttribute("data-met")).toBe(true);
    expect(met!.querySelector("svg")?.dataset.icon).toBe("Check");
    expect(unmet!.hasAttribute("data-met")).toBe(false);
    expect(unmet!.querySelector("svg")).toBeNull();
    expect(unmet!.querySelector(".rounded-full")).not.toBeNull();
    for (const item of [met!, unmet!]) {
      expect(item.firstElementChild?.className).toContain("size-4");
      expect(item.firstElementChild?.getAttribute("aria-hidden")).toBe("true");
    }
  });

  it("tells screen readers whether each item is met", () => {
    render(
      <RequirementList
        title="Password must include"
        items={ITEMS}
        metLabel="met"
        notMetLabel="not met"
      />,
    );
    expect(screen.getByText("Password must include")).toBeTruthy();
    const [met, unmet] = screen.getAllByRole("listitem");
    expect(met!.textContent).toBe("At least 10 characters, met");
    expect(unmet!.textContent).toBe("One uppercase letter, not met");
  });
});
