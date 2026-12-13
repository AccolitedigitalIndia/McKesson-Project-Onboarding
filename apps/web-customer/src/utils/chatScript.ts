import type {
  CustomerProfile,
  RegulatoryVerificationRecord,
  RequirementsConfigItem,
} from "@mckesson/api-types";

export type ChatTopic = {
  index: number;
  checklistLabel: string;
  agentMessage: string;
  ctaOptions: { label: string; responseText: string }[];
};

function formatCurrency(amount: number): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(amount);
}

export function buildChatScript(
  customer: CustomerProfile,
  validationRecords: RegulatoryVerificationRecord[],
  requirements: RequirementsConfigItem[],
): ChatTopic[] {
  const { businessInfo, legalAddress } = customer;
  const dba = businessInfo.dba ? `, DBA **${businessInfo.dba}**` : "";
  const taxLast4 = businessInfo.taxId.slice(-4);
  const hin = validationRecords.find((r) => r.type === "hin");
  const dea = validationRecords.find((r) => r.type === "dea");
  const stateLicense = validationRecords.find((r) => r.type === "state_license");
  const deaId = dea?.identifier ?? businessInfo.dea ?? "on file";
  const annualSpend = businessInfo.estimatedAnnualPurchaseUsd;
  const preselectedLabels = requirements
    .filter((r) => r.preselected)
    .map((r) => `**${r.label}**`)
    .join(", ");

  return [
    {
      index: 0,
      checklistLabel: "Legal information",
      agentMessage: `I found your business registration: **${businessInfo.legalName}**${dba}. Does this look correct?`,
      ctaOptions: [
        { label: "Confirm", responseText: "Confirmed — legal information looks correct." },
        { label: "Make a Change", responseText: "I need to update my legal information." },
      ],
    },
    {
      index: 1,
      checklistLabel: "Confirm locations",
      agentMessage: `I found your primary location at **${legalAddress.city}, ${legalAddress.state}** (${legalAddress.line1}). Would you like to onboard this location?`,
      ctaOptions: [
        { label: "Yes, Confirm", responseText: "Yes, confirmed — onboard this location." },
        { label: "Add Another", responseText: "I'd like to add another location." },
      ],
    },
    {
      index: 2,
      checklistLabel: "HIN number & tax ID",
      agentMessage:
        hin?.status === "passed"
          ? `Tax ID ending in **${taxLast4}** is on file. Your HIN (**${hin.identifier ?? "on file"}**) has been verified. How would you like to proceed?`
          : `Tax ID ending in **${taxLast4}** is on file. No active HIN was found — I can expedite a new application (2–3 days) or use standard processing (4–6 weeks). Which do you prefer?`,
      ctaOptions:
        hin?.status === "passed"
          ? [
              { label: "Confirm", responseText: "Confirmed — tax ID and HIN look correct." },
              { label: "Update", responseText: "I need to update my HIN or tax ID." },
            ]
          : [
              { label: "Yes, Expedite Now", responseText: "Please expedite my HIN application." },
              { label: "Standard Processing", responseText: "Standard processing is fine." },
            ],
    },
    {
      index: 3,
      checklistLabel: "Compliance interview",
      agentMessage:
        dea?.status === "passed" && stateLicense?.status === "passed"
          ? `DEA **${deaId}** ✓ and state license ✓ — both verified. I'll need your compliance confirmation to proceed.`
          : `I'm reviewing your DEA and state license records. I'll need your compliance confirmation to proceed.`,
      ctaOptions: [
        { label: "Confirm Compliance", responseText: "Compliance confirmed — ready to proceed." },
        { label: "Schedule Review", responseText: "I'd like to schedule a compliance review." },
      ],
    },
    {
      index: 4,
      checklistLabel: "MID utilization",
      agentMessage: annualSpend
        ? `Based on your expected spend of **${formatCurrency(annualSpend)}**, I've configured your MID setup. Does this look correct?`
        : `I've set up your MID configuration based on your account profile. Does this look correct?`,
      ctaOptions: [
        { label: "Confirm", responseText: "Confirmed — MID configuration looks correct." },
        { label: "Update", responseText: "I need to update my MID configuration." },
      ],
    },
    {
      index: 5,
      checklistLabel: "Required contracts",
      agentMessage: preselectedLabels
        ? `Last step — your profile requires: ${preselectedLabels}. Ready to proceed to document upload?`
        : `Last step — your profile requires standard McKesson contracts. Ready to proceed to document upload?`,
      ctaOptions: [
        { label: "Proceed to Upload", responseText: "Ready — proceed to document upload." },
        { label: "Review First", responseText: "I'd like to review the contracts first." },
      ],
    },
  ];
}

export function buildChatGreeting(firstName: string): string {
  return `Hi ${firstName}! I'm Mack, your McKesson Onboarding Agent. I'm here to help us stay on track for your targeted go-live. I've already pulled details from your conversations with your McKesson rep. Let's review together.`;
}
