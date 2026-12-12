import { describe, expect, it } from "vitest";
import type {
  AIInsightItem,
  Contact,
  CustomerProfile,
  RegulatoryVerificationRecord,
} from "@mckesson/api-types";
import { toCustomerReviewData } from "../toCustomerReviewData";
import type { CustomerExtras } from "../mockCustomerReview";

const baseContact: Contact = {
  role: "primary",
  firstName: "Amit",
  lastName: "Patel",
  title: "Owner",
  email: "amit@example.test",
  phone: "+1 (555) 123-4567",
};

const baseProfile: CustomerProfile = {
  id: "cust-test",
  archetype: "independent_pharmacy",
  businessInfo: {
    legalName: "Test Co LLC",
    dba: "Test Co",
    taxId: "12-3456789",
    estimatedAnnualPurchaseUsd: 1_000_000,
  },
  legalAddress: { line1: "1 Main St", city: "Boston", state: "MA", zip: "02108" },
  shipToAddresses: [],
  contacts: [baseContact],
  verifications: [],
  createdAt: "2026-04-01T00:00:00Z",
  updatedAt: "2026-04-15T00:00:00Z",
};

const baseExtras: CustomerExtras = {
  onboarding: {
    status: "draft",
    currentStep: "Verify Data",
    completedSteps: ["Business Info"],
    confidenceScore: 0.5,
    updatedAt: "2026-04-10T00:00:00Z",
  },
  documents: [],
  internal: { riskProfile: "low", riskScore: 10, complianceNotes: [] },
};

describe("toCustomerReviewData", () => {
  it("maps a happy-path profile to CustomerReviewData", () => {
    const result = toCustomerReviewData(baseProfile, [], [], baseExtras);
    expect(result.customer.legalName).toBe("Test Co LLC");
    expect(result.customer.dba).toBe("Test Co");
    expect(result.customer.primaryContact.name).toBe("Amit Patel");
    expect(result.customer.primaryContact.email).toBe("amit@example.test");
    expect(result.customer.estimatedAnnualPurchaseUsd).toBe(1_000_000);
    expect(result.onboarding).toEqual(baseExtras.onboarding);
  });

  it("falls back to placeholder when no primary contact exists", () => {
    const profile: CustomerProfile = { ...baseProfile, contacts: [] };
    const result = toCustomerReviewData(profile, [], [], baseExtras);
    expect(result.customer.primaryContact.name).toBe("—");
    expect(result.customer.primaryContact.email).toBe("—");
    expect(result.customer.primaryContact.phone).toBe("—");
    expect(result.customer.primaryContact.title).toBe("—");
  });

  it("uses the first non-primary contact when no contact is tagged primary", () => {
    const fallback: Contact = { ...baseContact, role: "secondary", firstName: "Sec" };
    const profile: CustomerProfile = { ...baseProfile, contacts: [fallback] };
    const result = toCustomerReviewData(profile, [], [], baseExtras);
    expect(result.customer.primaryContact.name).toBe("Sec Patel");
  });

  it("treats null dba and null estimatedAnnualPurchaseUsd as defaults", () => {
    const profile: CustomerProfile = {
      ...baseProfile,
      businessInfo: { ...baseProfile.businessInfo, dba: null, estimatedAnnualPurchaseUsd: null },
    };
    const result = toCustomerReviewData(profile, [], [], baseExtras);
    expect(result.customer.dba).toBeNull();
    expect(result.customer.estimatedAnnualPurchaseUsd).toBeNull();
  });

  it("prefers /validation records over CustomerProfile.verifications on dedup", () => {
    const onProfile: RegulatoryVerificationRecord = {
      type: "dea",
      id: "verif-dea-profile",
      identifier: "DE9999999",
      status: "pending",
      issues: [],
    };
    const onValidation: RegulatoryVerificationRecord = {
      type: "dea",
      id: "verif-dea-validation",
      identifier: "DE9999999",
      status: "passed",
      issues: [],
      source: "dea_broker",
    };
    const profile: CustomerProfile = { ...baseProfile, verifications: [onProfile] };
    const result = toCustomerReviewData(profile, [onValidation], [], baseExtras);
    expect(result.verifications).toHaveLength(1);
    expect(result.verifications[0]?.status).toBe("passed");
    expect(result.verifications[0]?.source).toBe("dea_broker");
  });

  it("appends profile verifications that the validation list doesn't cover", () => {
    const onProfile: RegulatoryVerificationRecord = {
      type: "gln",
      id: "verif-gln-profile",
      identifier: "1100001234567",
      status: "passed",
      issues: [],
    };
    const onValidation: RegulatoryVerificationRecord = {
      type: "dea",
      id: "verif-dea-only-validation",
      identifier: "DE111",
      status: "passed",
      issues: [],
    };
    const profile: CustomerProfile = { ...baseProfile, verifications: [onProfile] };
    const result = toCustomerReviewData(profile, [onValidation], [], baseExtras);
    expect(result.verifications).toHaveLength(2);
    expect(result.verifications.map((v) => v.type)).toEqual(["dea", "gln"]);
  });

  it("passes through insights and extras unchanged", () => {
    const insights: AIInsightItem[] = [
      {
        id: "i-1",
        customerId: "cust-test",
        type: "info",
        summaryBullets: ["one"],
        confidence: 0.9,
        source: "test",
      },
    ];
    const extras: CustomerExtras = {
      ...baseExtras,
      documents: [
        { id: "d-1", name: "a.pdf", uploadedAt: "2026-04-01T00:00:00Z", status: "approved" },
      ],
      internal: { riskProfile: "high", riskScore: 99, complianceNotes: ["watch this"] },
    };
    const result = toCustomerReviewData(baseProfile, [], insights, extras);
    expect(result.insights).toEqual(insights);
    expect(result.documents).toEqual(extras.documents);
    expect(result.internal).toEqual(extras.internal);
  });
});
