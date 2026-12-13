import type {
  AIInsightItem,
  Contact,
  CustomerProfile,
  RegulatoryVerificationRecord,
} from "@mckesson/api-types";
import type { CustomerExtras, CustomerReviewData } from "./mockCustomerReview";

// Pure adapter: maps the I1.2 query results (CustomerProfile, validations,
// insights) plus the still-mocked extras (documents, internal review notes,
// onboarding-progress overlay) into the CustomerReviewData shape that
// components/internal/CustomerReview.tsx consumes.
//
// Splitting the adapter from the route component keeps the field-mapping
// logic unit-testable without spinning up TanStack Query or the auth
// provider — and gives us a single edit point when individual sections
// graduate from mock to real (B1.3 documents endpoint, etc).

const CONTACT_FALLBACK = "—";

export function toCustomerReviewData(
  profile: CustomerProfile,
  validations: RegulatoryVerificationRecord[],
  insights: AIInsightItem[],
  extras: CustomerExtras,
): CustomerReviewData {
  const primary = pickPrimaryContact(profile.contacts);

  return {
    customer: {
      id: profile.id,
      legalName: profile.businessInfo.legalName,
      dba: profile.businessInfo.dba ?? null,
      archetype: profile.archetype,
      primaryContact: {
        name: formatName(primary),
        title: primary?.title ?? CONTACT_FALLBACK,
        email: primary?.email ?? CONTACT_FALLBACK,
        phone: primary?.phone ?? CONTACT_FALLBACK,
      },
      legalAddress: {
        line1: profile.legalAddress.line1,
        city: profile.legalAddress.city,
        state: profile.legalAddress.state,
        zip: profile.legalAddress.zip,
      },
      estimatedAnnualPurchaseUsd: profile.businessInfo.estimatedAnnualPurchaseUsd ?? null,
    },
    onboarding: {
      ...extras.onboarding,
      // Override the mocked status with the real currentSubmission.status when
      // the customer has actually submitted. Mock still drives currentStep,
      // confidenceScore, updatedAt — those don't have backend counterparts yet.
      status: profile.currentSubmission?.status ?? extras.onboarding.status,
    },
    verifications: dedupeVerifications(profile.verifications, validations),
    documents: extras.documents,
    insights,
    internal: extras.internal,
  };
}

// Prefer the contact tagged `primary`; otherwise fall back to the first
// available contact so a partially-seeded customer still renders a name.
function pickPrimaryContact(contacts: Contact[]): Contact | undefined {
  return contacts.find((c) => c.role === "primary") ?? contacts[0];
}

function formatName(contact: Contact | undefined): string {
  if (!contact) return CONTACT_FALLBACK;
  const parts = [contact.firstName, contact.lastName].filter(Boolean);
  return parts.length > 0 ? parts.join(" ") : CONTACT_FALLBACK;
}

// CustomerProfile.verifications and the /validation endpoint can carry the
// same record (same type + identifier). The /validation response is
// authoritative when both are present — it's the live re-check output —
// so it wins on conflict and any verification on the profile not present
// in the live list is appended.
function dedupeVerifications(
  fromProfile: RegulatoryVerificationRecord[],
  fromValidation: RegulatoryVerificationRecord[],
): RegulatoryVerificationRecord[] {
  const key = (r: RegulatoryVerificationRecord) => `${r.type}::${r.identifier ?? ""}`;
  const seen = new Set(fromValidation.map(key));
  const tail = fromProfile.filter((r) => !seen.has(key(r)));
  return [...fromValidation, ...tail];
}
