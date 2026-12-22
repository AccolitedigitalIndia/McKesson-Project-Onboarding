import { describe, expect, it } from "vitest";
import { Route } from "../login/error";

// The failure screen shows a support reference only when it is well formed, so the address cannot
// put text on the screen. A reference may carry an opaque reason code (MCK-AUTH-R01-48213).
function refOf(ref: unknown): string | undefined {
  const validate = Route.options.validateSearch as (s: Record<string, unknown>) => { ref?: string };
  return validate({ ref, who: "staff" }).ref;
}

describe("the sign-in failure screen reference", () => {
  it("shows a plain reference", () => {
    expect(refOf("MCK-AUTH-48213")).toBe("MCK-AUTH-48213");
  });

  it("shows a reference that carries a reason code", () => {
    expect(refOf("MCK-AUTH-R01-48213")).toBe("MCK-AUTH-R01-48213");
  });

  it.each([
    "MCK-AUTH-R01-4821",
    "MCK-AUTH-r01-48213",
    "MCK-AUTH-R1-48213",
    "<b>x</b>",
    "MCK-AUTH-R01-R02-48213",
    5,
  ])("drops a reference that is not well formed (%s)", (bad) => {
    expect(refOf(bad)).toBeUndefined();
  });
});
