import { describe, expect, it } from "vitest";
import type { CustomerProfile } from "@mckesson/api-types";
import { toPipelineCustomer } from "../pipelineOverlay";

function makeProfile(overrides: Partial<CustomerProfile> = {}): CustomerProfile {
  return {
    id: "cust-patel-ophthalmology",
    businessInfo: {
      legalName: "Patel Retina Specialists, LLC",
      dba: "Patel Ophthalmology",
      taxId: "00-0000000",
    },
    legalAddress: { line1: "1 Main", city: "Anywhere", state: "OH", zip: "00000" },
    shipToAddresses: [],
    contacts: [],
    archetype: "independent_pharmacy",
    verifications: [],
    createdAt: "2026-04-01T00:00:00Z",
    updatedAt: "2026-04-16T14:30:00Z",
    ...overrides,
  };
}

describe("toPipelineCustomer", () => {
  it("uses dba for the display name when present", () => {
    const result = toPipelineCustomer(makeProfile());
    expect(result.name).toBe("Patel Ophthalmology");
  });

  it("falls back to legalName when dba is null", () => {
    const result = toPipelineCustomer(
      makeProfile({
        id: "cust-midwest-health-alliance",
        businessInfo: {
          legalName: "Midwest Health Alliance, Inc.",
          dba: null,
          taxId: "00-0000000",
        },
      }),
    );
    expect(result.name).toBe("Midwest Health Alliance, Inc.");
  });

  it("merges overlay narrative columns for known customer ids", () => {
    const result = toPipelineCustomer(makeProfile());
    expect(result.currentStep).toBe("Configure Requirements");
    expect(result.status).toBe("active");
    expect(result.assignee).toBe("Tiffany Ritz");
  });

  it("uses safe defaults for unknown customer ids so future fixtures don't crash the table", () => {
    const result = toPipelineCustomer(makeProfile({ id: "cust-future-fixture" }));
    expect(result.status).toBe("pending");
    expect(result.assignee).toBe("Unassigned");
    expect(result.currentStep).toBeTruthy();
  });

  it("derives lastActivityAt from CustomerProfile.updatedAt", () => {
    const result = toPipelineCustomer(makeProfile({ updatedAt: "2026-04-20T09:00:00Z" }));
    expect(result.lastActivityAt).toBe("2026-04-20T09:00:00Z");
  });
});
