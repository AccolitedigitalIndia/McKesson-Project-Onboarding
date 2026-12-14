import { PASSWORD_RULES } from "@mckesson/api-types";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { PASSWORD_RULE_LABELS } from "../../../content/signinCopy";

// The password rules live in three places (shared schema, screen copy,
// backend policy). This keeps them from drifting apart.
describe("password rules stay in sync", () => {
  const ids = PASSWORD_RULES.map((r) => r.id).sort();

  it("every rule has a label and every label a rule", () => {
    expect(Object.keys(PASSWORD_RULE_LABELS).sort()).toEqual(ids);
  });

  it("the backend policy defines the same rules and minimum length", () => {
    const py = readFileSync(
      join(
        __dirname,
        "../../../../../mckesson-onboard-bff-customer/src/app/signin/password_policy.py",
      ),
      "utf-8",
    );
    const pyIds = [...py.matchAll(/^\s+"([a-z_]+)": lambda/gm)].map((m) => m[1]).sort();
    expect(pyIds).toEqual(ids);
    expect(py).toMatch(/MIN_LENGTH = 10\b/);
    expect(PASSWORD_RULES.find((r) => r.id === "min_length")!.test("x".repeat(10))).toBe(true);
    expect(PASSWORD_RULES.find((r) => r.id === "min_length")!.test("x".repeat(9))).toBe(false);
  });
});
