import { describe, it, expect } from "vitest";
import { generateSmsPreview, generateEmailPreview, type MessageTone } from "../messageTemplates";
import type { RequirementsConfigItem } from "@mckesson/api-types";

const noReqs: RequirementsConfigItem[] = [];

const complianceReqs: RequirementsConfigItem[] = [
  {
    id: "dea_license",
    label: "DEA License",
    description: "DEA registration",
    category: "regulatory_verification",
    required: true,
    preselected: true,
    appliesToArchetypes: ["independent_pharmacy"],
  },
];

const financialReqs: RequirementsConfigItem[] = [
  {
    id: "financial_statements",
    label: "Financial Statements",
    description: "Last 2 years",
    category: "financial_documentation",
    required: true,
    preselected: false,
    appliesToArchetypes: ["gpo"],
  },
];

const documentReqs: RequirementsConfigItem[] = [
  {
    id: "insurance_certificate",
    label: "Insurance Certificate",
    description: "Proof of insurance",
    category: "financial_documentation",
    required: true,
    preselected: false,
    appliesToArchetypes: ["independent_pharmacy"],
  },
];

describe("generateSmsPreview", () => {
  it("professional tone", () => {
    expect(generateSmsPreview("Dr. Patel", noReqs, "professional")).toMatchSnapshot();
  });

  it("energetic tone", () => {
    expect(generateSmsPreview("Dr. Patel", noReqs, "energetic")).toMatchSnapshot();
  });

  it("tone change produces different content", () => {
    const pro = generateSmsPreview("Dr. Patel", noReqs, "professional");
    const eng = generateSmsPreview("Dr. Patel", noReqs, "energetic");
    expect(pro.content).not.toEqual(eng.content);
  });

  it("energetic copy uses neutral entity label", () => {
    const result = generateSmsPreview("Test", noReqs, "energetic");
    expect(result.content).toContain("organization");
  });

  it("compliance requirements inject verification sentence", () => {
    const result = generateSmsPreview("Dr. Patel", complianceReqs, "professional");
    expect(result.content).toContain("DEA verification");
  });

  it("financial requirements inject financial sentence", () => {
    const result = generateSmsPreview("Test Org", financialReqs, "professional");
    expect(result.content).toContain("Financial documentation");
  });

  it("document requirements inject supporting documents sentence", () => {
    const result = generateSmsPreview("Dr. Patel", documentReqs, "professional");
    expect(result.content).toContain("supporting documents");
  });

  it("includes phone in to field when provided", () => {
    const result = generateSmsPreview("Dr. Patel", noReqs, "professional", "+15551234567");
    expect(result.to).toBe("+15551234567");
  });
});

describe("generateEmailPreview", () => {
  it("professional tone", () => {
    expect(generateEmailPreview("Dr. Patel", noReqs, "professional")).toMatchSnapshot();
  });

  it("energetic tone", () => {
    expect(generateEmailPreview("Dr. Patel", noReqs, "energetic")).toMatchSnapshot();
  });

  it("always includes a subject line", () => {
    const tones: MessageTone[] = ["professional", "energetic"];
    for (const tone of tones) {
      const result = generateEmailPreview("Dr. Patel", noReqs, tone);
      expect(result.subject).toBeDefined();
      expect(result.subject.length).toBeGreaterThan(0);
    }
  });

  it("tone change produces different subject and content", () => {
    const pro = generateEmailPreview("Dr. Patel", noReqs, "professional");
    const eng = generateEmailPreview("Dr. Patel", noReqs, "energetic");
    expect(pro.subject).not.toEqual(eng.subject);
    expect(pro.content).not.toEqual(eng.content);
  });

  it("energetic tone uses neutral entity label", () => {
    const result = generateEmailPreview("Sunrise LTC", noReqs, "energetic");
    expect(result.content).toContain("organization");
  });

  it("compliance requirements inject verification sentence in email", () => {
    const result = generateEmailPreview("Dr. Patel", complianceReqs, "professional");
    expect(result.content).toContain("DEA verification");
  });

  it("document requirements inject supporting documents sentence in professional email", () => {
    const result = generateEmailPreview("Dr. Patel", documentReqs, "professional");
    expect(result.content).toContain("supporting documents");
  });

  it("document requirements inject supporting documents sentence in energetic email", () => {
    const result = generateEmailPreview("Dr. Patel", documentReqs, "energetic");
    expect(result.content).toContain("supporting documents");
  });

  it("includes email in to field when provided", () => {
    const result = generateEmailPreview(
      "Dr. Patel",
      noReqs,
      "professional",
      "dr.patel@example.com",
    );
    expect(result.to).toBe("dr.patel@example.com");
  });
});
