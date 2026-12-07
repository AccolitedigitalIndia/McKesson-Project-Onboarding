// Author: Mehzabeen Malik

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Alert, type AlertType } from "../src";

describe("Alert", () => {
  it("is an error alert by default, announced at once", () => {
    render(<Alert title="That code isn't right">Try again.</Alert>);
    const alert = screen.getByRole("alert");
    expect(alert.dataset.type).toBe("error");
    expect(alert.className).toContain("bg-(--alert-error-bg)");
    expect(alert.querySelector("svg")?.dataset.icon).toBe("Error");
  });

  it.each<[AlertType, "alert" | "status", string]>([
    ["info", "status", "Info"],
    ["warning", "alert", "Warning"],
    ["success", "status", "Verified"],
  ])("%s uses role=%s and the %s icon", (type, role, icon) => {
    render(<Alert type={type}>Text</Alert>);
    const alert = screen.getByRole(role);
    expect(alert.className).toContain(`bg-(--alert-${type}-bg)`);
    const svg = alert.querySelector("svg");
    expect(svg?.dataset.icon).toBe(icon);
    expect(svg?.getAttribute("aria-hidden")).toBe("true");
    expect(svg?.getAttribute("width")).toBe("16");
  });
});
