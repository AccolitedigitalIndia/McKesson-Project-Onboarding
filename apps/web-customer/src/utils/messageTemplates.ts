import type { RequirementsConfigItem } from "@mckesson/api-types";

export type MessageTone = "professional" | "energetic";

export interface SmsPreview {
  to?: string;
  content: string;
}

export interface EmailPreview {
  to?: string;
  subject: string;
  content: string;
}

const ENTITY = "organization";

// TODO(F1.6 follow-up): key off item.category once the RequirementCategory
// vocabulary covers the "supporting documents" sentence (currently only
// financial_documentation + regulatory_verification).
const COMPLIANCE_IDS = ["dea", "npi", "state_license", "accreditation", "gln", "hin"];
const FINANCIAL_IDS = ["financial_statements", "credit", "bank_reference"];
const DOCUMENT_IDS = ["documents", "upload", "insurance_certificate", "w9"];

function requirementSentences(reqs: RequirementsConfigItem[]): string {
  const ids = reqs.map((r) => r.id.toLowerCase());
  const sentences: string[] = [];
  if (ids.some((id) => COMPLIANCE_IDS.some((c) => id.includes(c)))) {
    sentences.push("Your DEA verification and compliance documentation will be confirmed.");
  }
  if (ids.some((id) => FINANCIAL_IDS.some((f) => id.includes(f)))) {
    sentences.push("Financial documentation will be reviewed as part of this process.");
  }
  if (ids.some((id) => DOCUMENT_IDS.some((d) => id.includes(d)))) {
    sentences.push("Please have your supporting documents ready in the portal.");
  }
  return sentences.length > 0 ? " " + sentences.join(" ") : "";
}

export function generateSmsPreview(
  customerName: string,
  selectedRequirements: RequirementsConfigItem[],
  tone: MessageTone,
  phone?: string,
): SmsPreview {
  const reqSentences = requirementSentences(selectedRequirements);

  const content =
    tone === "professional"
      ? `Dear ${customerName}, McKesson is pleased to begin your onboarding. Please access your secure portal to complete required documentation.${reqSentences}`
      : `Hi ${customerName}! We're excited to start your revenue-ready journey with McKesson. Click here to access your personalized ${ENTITY} setup portal.${reqSentences}`;

  return { to: phone, content };
}

export function generateEmailPreview(
  customerName: string,
  selectedRequirements: RequirementsConfigItem[],
  tone: MessageTone,
  email?: string,
): EmailPreview {
  const entity = ENTITY;
  const reqSentences = requirementSentences(selectedRequirements);

  if (tone === "professional") {
    return {
      to: email,
      subject: `McKesson Onboarding — Action Required`,
      content: `Dear ${customerName},\n\nWe are initiating your structured onboarding with McKesson. Your dedicated onboarding portal is now available to guide you through each required step.\n\n${reqSentences.trim() ? reqSentences.trim() + "\n\n" : ""}Please log in at your earliest convenience to review and complete the process.\n\nThank you,\nMcKesson Onboarding Team`,
    };
  }

  return {
    to: email,
    subject: `Welcome to McKesson — Let's Get Started!`,
    content: `Dear ${customerName},\n\nWe're thrilled to partner with your ${entity}! Your personalized onboarding portal is ready and we can't wait to help you get revenue-ready with McKesson.\n\n${reqSentences.trim() ? reqSentences.trim() + "\n\n" : ""}Click the link below to jump in — our team is here every step of the way!\n\nExcitedly,\nMcKesson Onboarding Team`,
  };
}
