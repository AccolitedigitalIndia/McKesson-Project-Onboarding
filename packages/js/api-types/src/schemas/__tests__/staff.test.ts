import { describe, expect, it } from "vitest";
import { StaffAccessSchema } from "../staff";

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
