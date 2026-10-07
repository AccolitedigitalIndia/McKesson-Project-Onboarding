import type { Archetype } from "@lasso/api-types";

export type ArchetypePersonalization = {
  entityName: string;
  entityNamePlural: string;
  step1Title: string;
  step1Subtitle: string;
  step2Title: string;
  step2Subtitle: string;
  step3Title: string;
  step3CtaLabel: string;
  welcomeTagline: string;
  insightBadgeLabel: string;
};

const ARCHETYPE_PERSONALIZATION: Record<Archetype, ArchetypePersonalization> = {
  independent_pharmacy: {
    entityName: "pharmacy",
    entityNamePlural: "pharmacies",
    step1Title: "Verify Pharmacy Information",
    step1Subtitle:
      "Review and confirm your pharmacy's automatically verified details before continuing.",
    step2Title: "Configure Pharmacy Requirements",
    step2Subtitle: "Select the documentation and agreements required for this pharmacy.",
    step3Title: "Review & Send Pharmacy Onboarding",
    step3CtaLabel: "Send Onboarding Link to Pharmacy",
    welcomeTagline: "Your personalized pharmacy onboarding experience is ready.",
    insightBadgeLabel: "Pharmacy Insights",
  },
  healthcare_network: {
    entityName: "network",
    entityNamePlural: "networks",
    step1Title: "Verify Network Information",
    step1Subtitle:
      "Review and confirm your health network's automatically verified details before continuing.",
    step2Title: "Configure Network Requirements",
    step2Subtitle: "Select the documentation and agreements required for this healthcare network.",
    step3Title: "Review & Send Network Onboarding",
    step3CtaLabel: "Send Onboarding Link to Network",
    welcomeTagline: "Your personalized network onboarding experience is ready.",
    insightBadgeLabel: "Network Insights",
  },
  gpo: {
    entityName: "organization",
    entityNamePlural: "organizations",
    step1Title: "Verify GPO Information",
    step1Subtitle:
      "Review and confirm your group purchasing organization's automatically verified details.",
    step2Title: "Configure GPO Requirements",
    step2Subtitle: "Select the documentation and agreements required for this GPO.",
    step3Title: "Review & Send GPO Onboarding",
    step3CtaLabel: "Send Onboarding Link to Organization",
    welcomeTagline: "Your personalized GPO onboarding experience is ready.",
    insightBadgeLabel: "GPO Insights",
  },
  ltc_facility: {
    entityName: "facility",
    entityNamePlural: "facilities",
    step1Title: "Verify Facility Information",
    step1Subtitle:
      "Review and confirm your long-term care facility's automatically verified details.",
    step2Title: "Configure Facility Requirements",
    step2Subtitle: "Select the documentation and agreements required for this LTC facility.",
    step3Title: "Review & Send Facility Onboarding",
    step3CtaLabel: "Send Onboarding Link to Facility",
    welcomeTagline: "Your personalized facility onboarding experience is ready.",
    insightBadgeLabel: "Facility Insights",
  },
  other: {
    entityName: "organization",
    entityNamePlural: "organizations",
    step1Title: "Verify Customer Data",
    step1Subtitle: "Review and confirm automatically verified information before continuing.",
    step2Title: "Configure Requirements",
    step2Subtitle: "Select the documentation and agreements required for this customer.",
    step3Title: "Review & Send",
    step3CtaLabel: "Confirm & Send Onboarding Link",
    welcomeTagline: "Your personalized onboarding experience is ready.",
    insightBadgeLabel: "AI Insights",
  },
};

export function getArchetypePersonalization(
  archetype: Archetype | undefined,
): ArchetypePersonalization {
  return ARCHETYPE_PERSONALIZATION[archetype ?? "other"];
}
