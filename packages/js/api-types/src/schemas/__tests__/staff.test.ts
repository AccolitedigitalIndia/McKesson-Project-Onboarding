/**
 * Staff roles: the Zod contract must match StaffRole / STAFF_ROLE_LABELS in onboard-schemas
 * (packages/python/mckesson-onboard-shared-api/src/shared_api/schemas.py), key for key, label for label, in order.
 * Reading across packages is intentional: both sides share one list.
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { STAFF_ROLE_LABELS, STAFF_ROLE_ORDER, staffRolesIn } from "../index.js";
import { HandoffReadinessSchema, StaffAccessSchema } from "../staff";

const PY_SCHEMAS = join(
  import.meta.dirname,
  "../../../../../python/mckesson-onboard-shared-api/src/shared_api/schemas.py",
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
    expect(STAFF_ROLE_ORDER).toContain("bd.sales_ae");
    expect(STAFF_ROLE_ORDER).not.toContain("credit.team_lead");
  });

  it("picks the known roles out of an access answer, in order", () => {
    expect(
      staffRolesIn(["admin", "mdm.specialist", "regulatory.lead", "onboarding.team_lead"]),
    ).toEqual(["onboarding.team_lead", "mdm.specialist"]);
  });
});

const full = {
  status: "granted",
  roles: ["specialist"],
  name: "Ana",
  email: "ana@example.invalid",
  tenants: [
    { code: "MCKESSON", name: "McKesson" },
    { code: "PS", name: "Provider Solutions" },
  ],
  is_super: true,
};

describe("StaffAccessSchema tenants", () => {
  it("parses a full response", () => {
    const parsed = StaffAccessSchema.parse(full);
    expect(parsed.tenants.map((t) => t.code)).toEqual(["MCKESSON", "PS"]);
    expect(parsed.is_super).toBe(true);
  });

  it("falls back to no tenants and not super when the fields are missing", () => {
    const { tenants: _t, is_super: _s, ...older } = full;
    const parsed = StaffAccessSchema.parse(older);
    expect(parsed.tenants).toEqual([]);
    expect(parsed.is_super).toBe(false);
  });

  it("falls back to no tenants when an entry is malformed", () => {
    const parsed = StaffAccessSchema.parse({
      ...full,
      tenants: [{ code: "PS" }],
    });
    expect(parsed.tenants).toEqual([]);
  });

  it("never reads a non-boolean is_super as true", () => {
    expect(StaffAccessSchema.parse({ ...full, is_super: "true" }).is_super).toBe(false);
  });
});

describe("HandoffReadinessSchema", () => {
  it("parses the worker's answer", () => {
    const parsed = HandoffReadinessSchema.parse({
      onboarding_id: "7a6a2478-6ec4-462d-b34b-e2c628d61f32",
      functions: [
        {
          key: "credit",
          label: "Credit",
          status: "in_progress",
          done_count: 1,
          total: 2,
          milestones: [
            { key: "intake_complete", label: "Customer intake complete", done: true, next: false },
            {
              key: "credit_documents_received",
              label: "Credit documents received",
              done: false,
              next: true,
            },
          ],
        },
      ],
    });
    expect(parsed.functions[0]?.milestones.filter((m) => m.next)).toHaveLength(1);
  });

  it("refuses a status it does not know", () => {
    expect(() =>
      HandoffReadinessSchema.parse({
        onboarding_id: "x",
        functions: [
          { key: "k", label: "K", status: "blocked", done_count: 0, total: 0, milestones: [] },
        ],
      }),
    ).toThrow();
  });
});
