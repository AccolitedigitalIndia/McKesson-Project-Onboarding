import { z } from "zod";
import { ActivationStageEnum, ArchetypeEnum, OnboardingStatusEnum } from "./onboarding";

export const ContactRoleEnum = z.enum(["primary", "legal", "secondary"]);
export type ContactRole = z.infer<typeof ContactRoleEnum>;

export const AddressSchema = z.object({
  line1: z.string(),
  line2: z.string().nullish(),
  city: z.string(),
  state: z.string(),
  zip: z.string(),
});
export type Address = z.infer<typeof AddressSchema>;

export const ContactSchema = z.object({
  role: ContactRoleEnum,
  firstName: z.string(),
  lastName: z.string(),
  title: z.string().nullish(),
  phone: z.string().nullish(),
  email: z.string().email().nullish(),
});
export type Contact = z.infer<typeof ContactSchema>;

export const BusinessInfoSchema = z.object({
  legalName: z.string(),
  dba: z.string().nullish(),
  specialty: z.string().nullish(),
  taxId: z.string(),
  npi: z.string().nullish(),
  dea: z.string().nullish(),
  gln: z.string().nullish(),
  hin: z.string().nullish(),
  stateLicenseNumber: z.string().nullish(),
  stateLicenseExpiry: z.string().nullish(),
  website: z.string().nullish(),
  estimatedAnnualPurchaseUsd: z.number().nullish(),
});
export type BusinessInfo = z.infer<typeof BusinessInfoSchema>;

export const RegulatoryVerificationRecordSchema = z.object({
  // Stable per-record handle. Distinct from `identifier` (the regulator's
  // external value) — `id` lets B1.9's override_warning action target one
  // specific warning without a (customerId, type) tuple.
  id: z.string().min(1).max(64),
  type: z.enum(["dea", "npi", "state_license", "accreditation", "credit", "gln", "hin"]),
  // Nullable for records where the identifier has not been provided yet
  // (e.g. an AI-initiated HIN lookup before the customer supplies a value).
  identifier: z.string().nullish(),
  status: z.enum(["passed", "warning", "failed", "pending"]),
  source: z.string().nullish(),
  issues: z.array(z.string()).default([]),
  checkedAt: z.string().nullish(),
  details: z.string().nullish(),
});
export type RegulatoryVerificationRecord = z.infer<typeof RegulatoryVerificationRecordSchema>;

// Active onboarding submission projected onto the customer surface so the M1
// dashboard can show high-level state and reach action endpoints without a
// second call. `status` is the lifecycle (drives action-button visibility);
// `currentStage` is the activation timeline (drives the stepper UI).
export const CurrentSubmissionSchema = z.object({
  submissionId: z.string().min(1).max(64),
  status: OnboardingStatusEnum,
  currentStage: ActivationStageEnum,
  submittedAt: z.string(),
  approvedAt: z.string().nullish(),
});
export type CurrentSubmission = z.infer<typeof CurrentSubmissionSchema>;

export const ValidationResponseSchema = z.object({
  records: z.array(RegulatoryVerificationRecordSchema),
  confidenceScore: z.number().nullish(),
});
export type ValidationResponse = z.infer<typeof ValidationResponseSchema>;

export const CustomerProfileSchema = z.object({
  id: z.string(),
  businessInfo: BusinessInfoSchema,
  legalAddress: AddressSchema,
  shipToAddresses: z.array(AddressSchema).default([]),
  contacts: z.array(ContactSchema).default([]),
  archetype: ArchetypeEnum,
  verifications: z.array(RegulatoryVerificationRecordSchema).default([]),
  // Null until the customer's onboarding session has been submitted.
  currentSubmission: CurrentSubmissionSchema.nullish(),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type CustomerProfile = z.infer<typeof CustomerProfileSchema>;

// GET /me — the caller's identity and linked customer. `linked: false` means
// the Okta account is not tied to a customer record yet.
export const MeResponseSchema = z.object({
  userId: z.string(),
  email: z.string().nullish(),
  linked: z.boolean(),
  isInternal: z.boolean().default(false),
  customerId: z.string().nullish(),
  customerName: z.string().nullish(),
  role: z.string().nullish(),
});
export type MeResponse = z.infer<typeof MeResponseSchema>;
