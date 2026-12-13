import { describe, expect, it } from "vitest";
import { HandoffReadinessSchema, StaffAccessSchema } from "../staff";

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
