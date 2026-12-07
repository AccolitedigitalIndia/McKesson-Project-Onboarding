/**
 * Staff roles: the Zod contract must match StaffRole / STAFF_ROLE_LABELS in onboard-schemas
 * (packages/python/schemas/src/shared_api/schemas.py), key for key, label for label, in order.
 * Reading across packages is intentional: both sides share one list.
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { STAFF_ROLE_LABELS, STAFF_ROLE_ORDER, staffRolesIn } from "../index.js";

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
const members = Object.fromEntries(
  [
    ...pythonBlock(source, "class StaffRole(StrEnum):").matchAll(/^\s{4}(\w+) = "([a-z_.]+)"$/gm),
  ].map((m) => [m[1], m[2]]),
);

describe("staff roles", () => {
  it("lists the same keys as StaffRole in Python, in the same order", () => {
    expect(Object.values(members)).toEqual([...STAFF_ROLE_ORDER]);
  });

  it("uses the same labels as STAFF_ROLE_LABELS in Python", () => {
    const block = pythonBlock(source, "STAFF_ROLE_LABELS: dict[StaffRole, str] = {");
    const labels = Object.fromEntries(
      [...block.matchAll(/StaffRole\.(\w+): "([^"]+)"/g)].map((m) => [members[m[1]!], m[2]]),
    );
    expect(labels).toEqual(STAFF_ROLE_LABELS);
  });

  it("has Sales / Account Manager and no Credit Team Lead", () => {
    expect(STAFF_ROLE_ORDER).toContain("sales.account_manager");
    expect(STAFF_ROLE_ORDER).not.toContain("credit.team_lead");
  });

  it("picks the known roles out of an access answer, in order", () => {
    expect(
      staffRolesIn(["admin", "mdm.specialist", "regulatory.lead", "onboarding.team_lead"]),
    ).toEqual(["onboarding.team_lead", "mdm.specialist"]);
  });
});
