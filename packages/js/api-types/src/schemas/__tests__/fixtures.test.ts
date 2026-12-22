/**
 * Contract tests: the seed fixtures served by the API must round-trip through
 * the shared Zod schemas. Guards against two regressions:
 *   1. Zod `.optional()` vs `.nullish()` drift — `.optional()` rejects explicit
 *      null, which pytest (Pydantic-only) doesn't catch.
 *   2. A future Pydantic→Zod generator that emits a stricter shape than the
 *      fixtures actually use.
 *
 * Fixtures live in apps/mckesson-onboard-bff-customer; reading across packages is intentional
 * so both sides share a single source of truth.
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  ArchetypeDefinitionSchema,
  CustomerProfileSchema,
  RequirementsConfigItemSchema,
} from "../index.js";

const FIXTURE_DIR = join(
  import.meta.dirname,
  "../../../../../../apps/mckesson-onboard-bff-customer/src/app/data",
);

function loadFixture(name: string): unknown[] {
  const raw = readFileSync(join(FIXTURE_DIR, name), "utf-8");
  const parsed = JSON.parse(raw);
  if (!Array.isArray(parsed)) {
    throw new Error(`Fixture ${name} must be a JSON array`);
  }
  return parsed;
}

describe("customers.json", () => {
  const customers = loadFixture("customers.json");

  it("loads five records", () => {
    expect(customers).toHaveLength(5);
  });

  it.each(customers.map((c, i) => [i, c]))(
    "record %i parses against CustomerProfileSchema",
    (_i, customer) => {
      const result = CustomerProfileSchema.safeParse(customer);
      if (!result.success) {
        throw new Error(`safeParse failed: ${JSON.stringify(result.error.issues, null, 2)}`);
      }
    },
  );

  it("accepts explicit null on nullable fields (hin regression)", () => {
    const patel = customers.find(
      (c): c is { id: string } => typeof c === "object" && c !== null && "id" in c,
    );
    expect(patel).toBeDefined();
    // Patel has businessInfo.hin === null; if this parses, .nullish() is in place.
    const result = CustomerProfileSchema.safeParse(
      customers.find(
        (c): c is Record<string, unknown> =>
          typeof c === "object" &&
          c !== null &&
          (c as Record<string, unknown>).id === "cust-patel-ophthalmology",
      ),
    );
    expect(result.success).toBe(true);
  });
});

describe("archetypes.json", () => {
  const archetypes = loadFixture("archetypes.json");

  it("loads five records", () => {
    expect(archetypes).toHaveLength(5);
  });

  it.each(archetypes.map((a, i) => [i, a]))(
    "record %i parses against ArchetypeDefinitionSchema",
    (_i, archetype) => {
      const result = ArchetypeDefinitionSchema.safeParse(archetype);
      if (!result.success) {
        throw new Error(`safeParse failed: ${JSON.stringify(result.error.issues, null, 2)}`);
      }
    },
  );
});

describe("requirements.json", () => {
  const requirements = loadFixture("requirements.json");

  it("loads at least one record", () => {
    expect(requirements.length).toBeGreaterThan(0);
  });

  it.each(requirements.map((r, i) => [i, r]))(
    "record %i parses against RequirementsConfigItemSchema",
    (_i, item) => {
      const result = RequirementsConfigItemSchema.safeParse(item);
      if (!result.success) {
        throw new Error(`safeParse failed: ${JSON.stringify(result.error.issues, null, 2)}`);
      }
    },
  );

  it("accepts explicit null on nullable fields (scopeNote/fieldRef regression)", () => {
    // Several regulatory items have scopeNote: null and fieldRef: null is absent
    // from some; the state_license record has both scopeNote: null and a valid
    // fieldRef string. If any null value rejects, .optional() has crept back in.
    const nullCases = requirements.filter(
      (r): r is Record<string, unknown> =>
        typeof r === "object" && r !== null && (r as Record<string, unknown>).scopeNote === null,
    );
    expect(nullCases.length).toBeGreaterThan(0);
    for (const item of nullCases) {
      const result = RequirementsConfigItemSchema.safeParse(item);
      expect(result.success).toBe(true);
    }
  });
});
