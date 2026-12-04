/**
 * Staff roles: the Zod contract must match StaffRole / STAFF_ROLE_LABELS in onboard-schemas
 * (packages/python/schemas/src/shared_api/schemas.py), key for key, label for label, in order.
 * Reading across packages is intentional: both sides share one list.
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { STAFF_ROLE_LABELS, STAFF_ROLE_ORDER, STAFF_ROLES, StaffAccessSchema } from "../index.js";

const PY_SCHEMAS = join(
  import.meta.dirname,
  "../../../../../python/schemas/src/shared_api/schemas.py",
);

function pythonBlock(source: string, start: string): string {
  const from = source.indexOf(start);
  if (from < 0) throw new Error(`${start} not found in schemas.py`);
  const end = source.indexOf("\n\n\n", from);
  return source.slice(from, end < 0 ? undefined : end);
}

const source = readFileSync(PY_SCHEMAS, "utf-8");

describe("staff roles", () => {
  it("lists the same keys as StaffRole in Python, in the same order", () => {
    const block = pythonBlock(source, "class StaffRole(StrEnum):");
    const keys = [...block.matchAll(/^\s{4}\w+ = "([a-z_]+)"$/gm)].map((m) => m[1]);
    expect(keys).toEqual([...STAFF_ROLE_ORDER]);
  });

  it("uses the same labels as STAFF_ROLE_LABELS in Python", () => {
    const block = pythonBlock(source, "STAFF_ROLE_LABELS: dict[StaffRole, str] = {");
    const labels = Object.fromEntries(
      [...block.matchAll(/StaffRole\.(\w+): "([^"]+)"/g)].map((m) => [m[1], m[2]]),
    );
    expect(labels).toEqual(STAFF_ROLE_LABELS);
  });

  it("has the six McKesson staff roles plus admin", () => {
    expect(Object.values(STAFF_ROLES)).toEqual([
      "onboarding_specialist",
      "onboarding_team_lead",
      "sales_account_manager",
      "credit_underwriting",
      "gpo_specialist",
      "mdm_specialist",
      "admin",
    ]);
  });

  it("parses an access response without a primaryRole (an older server)", () => {
    const access = StaffAccessSchema.parse({ status: "granted", roles: ["admin"] });
    expect(access.primaryRole).toBeNull();
    expect(access.roles).toEqual(["admin"]);
  });
});
