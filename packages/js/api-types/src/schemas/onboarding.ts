import { z } from "zod";

// Strips Unicode bidirectional/zero-width control characters from user-facing
// strings before they reach the DOM — prevents screen-reader spoofing via
// Trojan Source-style overrides in AI-generated content.
const safeString = (max: number) =>
  z
    .string()
    .max(max)
    .refine((s) => !/[\u200B-\u200D\u202A-\u202E\u2066-\u2069\uFEFF]/.test(s), {
      message: "Text contains disallowed Unicode control characters",
    });

export const StatusVariantEnum = z.enum(["success", "warning", "error", "pending"]);
export type StatusVariant = z.infer<typeof StatusVariantEnum>;

export const StatusEventSchema = z.object({
  id: z.string(),
  date: safeString(20),
  time: safeString(10),
  message: safeString(500),
  status: StatusVariantEnum.optional(),
});
export type StatusEvent = z.infer<typeof StatusEventSchema>;

export const ArchetypeEnum = z.enum([
  "healthcare_network",
  "gpo",
  "independent_pharmacy",
  "ltc_facility",
  "other",
]);
export type Archetype = z.infer<typeof ArchetypeEnum>;

export const VerificationStatusEnum = z.enum(["passed", "warning", "failed", "pending"]);
export type VerificationStatus = z.infer<typeof VerificationStatusEnum>;

export const VerificationTypeEnum = z.enum([
  "dea",
  "npi",
  "state_license",
  "accreditation",
  "credit",
  "gln",
  "hin",
]);
export type VerificationType = z.infer<typeof VerificationTypeEnum>;

export const OnboardingStatusEnum = z.enum([
  "draft",
  "in_review",
  "submitted",
  "approved",
  "rejected",
]);
export type OnboardingStatus = z.infer<typeof OnboardingStatusEnum>;

// The five wizard steps. Used in SaveRequest.step / SaveResponse.currentStep
// so the frontend and backend share one source of truth for the step
// names. Order in the enum mirrors the state machine's transition tuple
// (intake → verify → documents → review → submitted) but the validation
// rules live server-side — this is just the contract.
export const OnboardingStepEnum = z.enum(["intake", "verify", "documents", "review", "submitted"]);
export type OnboardingStep = z.infer<typeof OnboardingStepEnum>;

export const RiskProfileEnum = z.enum(["low", "medium", "high"]);
export type RiskProfile = z.infer<typeof RiskProfileEnum>;

export const ClassificationConfidence = z.enum(["high", "medium", "low", "needs_clarification"]);
export type ClassificationConfidence = z.infer<typeof ClassificationConfidence>;

export const InsightTypeEnum = z.enum(["suggestion", "warning", "info"]);
export type InsightType = z.infer<typeof InsightTypeEnum>;

export const RequirementCategoryEnum = z.enum([
  "financial_documentation",
  "regulatory_verification",
]);
export type RequirementCategory = z.infer<typeof RequirementCategoryEnum>;

// User-facing tab/section copy for each category. Lives next to the enum so
// that adding a new category causes a TypeScript build failure (Record key
// mismatch) until a label is provided — the failure mode this map exists to
// prevent is rendering raw snake_case identifiers in the UI.
export const REQUIREMENT_CATEGORY_LABELS: Record<RequirementCategory, string> = {
  financial_documentation: "Financial Documentation",
  regulatory_verification: "Regulatory Verification",
};

export const RequirementsConfigItemSchema = z.object({
  id: z.string(),
  label: safeString(256),
  description: safeString(1024),
  category: RequirementCategoryEnum,
  scopeNote: safeString(512).nullish(),
  fieldRef: z.string().nullish(),
  required: z.boolean().default(false),
  preselected: z.boolean().default(false),
  appliesToArchetypes: z.array(ArchetypeEnum).default([]),
});
export type RequirementsConfigItem = z.infer<typeof RequirementsConfigItemSchema>;

export const ArchetypeDefinitionSchema = z.object({
  id: ArchetypeEnum,
  label: z.string(),
  description: z.string(),
  requiredFields: z.array(z.string()).default([]),
  requiredDocuments: z.array(z.string()).default([]),
  riskProfile: RiskProfileEnum,
  defaultRequirements: z.array(z.string()).default([]),
});
export type ArchetypeDefinition = z.infer<typeof ArchetypeDefinitionSchema>;

export const AIInsightItemSchema = z.object({
  id: z.string(),
  customerId: z.string(),
  type: InsightTypeEnum,
  summaryBullets: z.array(safeString(500)).default([]),
  field: z.string().nullish(),
  confidence: z.number().min(0).max(1),
  source: z.string(),
});
export type AIInsightItem = z.infer<typeof AIInsightItemSchema>;

export const OnboardingStateSchema = z.object({
  id: z.string(),
  customerId: z.string(),
  archetype: ArchetypeEnum,
  status: OnboardingStatusEnum,
  completedSteps: z.array(z.string()).default([]),
  currentStep: z.string(),
  data: z.record(z.unknown()),
  insights: z.array(AIInsightItemSchema).default([]),
  confidenceScore: z.number().nullish(),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type OnboardingState = z.infer<typeof OnboardingStateSchema>;

// Per-submission failure-injection knob. Honored by /onboarding/submit only
// when DEMO_MODE=true on the API; silently ignored otherwise. Maps to
// specific stages in the activation simulator.
export const DemoFailureModeEnum = z.enum([
  "broker_timeout",
  "compliance_hold",
  "activation_failure",
]);
export type DemoFailureMode = z.infer<typeof DemoFailureModeEnum>;

export const ActivationStageEnum = z.enum([
  "queued",
  "broker_checks",
  "compliance_review",
  "account_provisioning",
  "activated",
]);
export type ActivationStage = z.infer<typeof ActivationStageEnum>;

export const ActivationStageStatusEnum = z.enum([
  "pending",
  "in_progress",
  "complete",
  "failed",
  "blocked",
]);
export type ActivationStageStatus = z.infer<typeof ActivationStageStatusEnum>;

export const ActivationStageItemSchema = z.object({
  id: ActivationStageEnum,
  label: z.string(),
  status: ActivationStageStatusEnum,
  failureReason: safeString(500).nullish(),
});
export type ActivationStageItem = z.infer<typeof ActivationStageItemSchema>;

// Caps mirror server-side Pydantic constraints on shared-py SaveRequest /
// SubmitRequest — 64-char id, 64-entry data dict, scalar-only value
// types in `data`, separate top-level `documents` carrying upload IDs
// (max 32 entries, each up to 64 chars). Server also enforces a 4096-
// char cap on individual data string values. Zod uses `unknown` for
// `data` values because TypeScript's structural typing makes the same
// scalar union awkward to express across arbitrary keys; the
// scalar-only rule is enforced server-side at validation time.
export const SaveRequestSchema = z.object({
  customerId: z.string().min(1).max(64),
  step: OnboardingStepEnum,
  data: z.record(z.unknown()).refine((d) => Object.keys(d).length <= 64, {
    message: "data must contain at most 64 entries",
  }),
  documents: z.array(z.string().max(64)).max(32).nullish(),
  // Opt-in flag for the LLM exception-resolution fanout on /save. Omit
  // (or pass false) to skip the 3–10s Claude fanout, which is the right
  // call until the smart-suggestion UI consumes `exceptionResolutions`.
  // Server-side Pydantic defaults to false, so omitting is equivalent.
  resolveExceptions: z.boolean().optional(),
});
export type SaveRequest = z.infer<typeof SaveRequestSchema>;

// LLM-resolved suggestions for verify_customer_data exceptions raised by
// the deterministic engine on /onboarding/save. `exceptionType` and
// `fields` are server-attached from the engine result; the rest mirror the
// underlying Claude tool shapes (suggest_next_steps / request_clarification
// in app.llm.workflow_tools). Discriminated on `kind` to mirror the
// shared-py ExceptionResolution union.
//
// Caps on the free-text fields mirror the Pydantic side — the server
// truncates LLM output to these bounds, so the FE can rely on them
// without re-validating before render.
export const SuggestNextStepsResolutionSchema = z.object({
  kind: z.literal("suggest_next_steps"),
  exceptionType: z.string(),
  fields: z.array(z.string()).max(32).default([]),
  summary: z.string().max(1000),
  steps: z.array(z.string().max(500)).max(12).default([]),
  canDefer: z.boolean(),
});
export type SuggestNextStepsResolution = z.infer<typeof SuggestNextStepsResolutionSchema>;

// `field` (singular) here mirrors the underlying request_clarification
// tool schema — Claude is asked to nominate one specific field to
// clarify on. Contrast with SuggestNextStepsResolution's plural
// `fields` list, which carries the full engine-attributed set
// because next-step suggestions span multiple missing fields.
export const RequestClarificationResolutionSchema = z.object({
  kind: z.literal("request_clarification"),
  exceptionType: z.string(),
  field: z.string().max(64),
  question: z.string().max(1000),
  candidateValues: z.array(z.string().max(256)).max(12).default([]),
});
export type RequestClarificationResolution = z.infer<typeof RequestClarificationResolutionSchema>;

export const ExceptionResolutionSchema = z.discriminatedUnion("kind", [
  SuggestNextStepsResolutionSchema,
  RequestClarificationResolutionSchema,
]);
export type ExceptionResolution = z.infer<typeof ExceptionResolutionSchema>;

export const SaveResponseSchema = z.object({
  customerId: z.string(),
  currentStep: OnboardingStepEnum,
  updatedAt: z.string(),
  confidenceScore: z.number().nullish(),
  // Empty list when the engine produced no exceptions, the LLM call
  // failed (graceful degradation), or the archetype isn't yet known.
  exceptionResolutions: z.array(ExceptionResolutionSchema).default([]),
});
export type SaveResponse = z.infer<typeof SaveResponseSchema>;

export const SubmitRequestSchema = z.object({
  customerId: z.string().min(1).max(64),
  demoFailureMode: DemoFailureModeEnum.nullish(),
  // PoC ONLY — recipient/subject/body sent verbatim to the backend so
  // it can relay to ACS. nullish keeps the field optional for callers
  // that don't need to send email (existing tests, etc.).
  recipientEmail: z.string().email().nullish(),
  emailSubject: z.string().max(200).nullish(),
  emailBody: z.string().max(5000).nullish(),
});
export type SubmitRequest = z.infer<typeof SubmitRequestSchema>;

export const EmailSendStatusEnum = z.enum(["sent", "failed", "skipped", "skipped_non_deliverable"]);
export type EmailSendStatus = z.infer<typeof EmailSendStatusEnum>;

export const SubmitResponseSchema = z.object({
  submissionId: z.string(),
  customerId: z.string(),
  submittedAt: z.string(),
  statusUrl: z.string(),
  executionHubUrl: z.string(),
  // PoC ONLY — populated only when the email path ran. nullish so
  // legacy responses (and the failure case where the route returns
  // before reaching the email block) decode cleanly.
  emailSendStatus: EmailSendStatusEnum.nullish(),
});
export type SubmitResponse = z.infer<typeof SubmitResponseSchema>;

export const OnboardingStatusResponseSchema = z.object({
  submissionId: z.string(),
  customerId: z.string(),
  currentStage: ActivationStageEnum,
  stages: z.array(ActivationStageItemSchema),
  submittedAt: z.string(),
  completedAt: z.string().nullish(),
  demoFailureMode: DemoFailureModeEnum.nullish(),
});
export type OnboardingStatusResponse = z.infer<typeof OnboardingStatusResponseSchema>;

// free_text_description is wrapped in <runtime_fields> server-side before
// reaching Claude (see app.workflows.runtime). Length caps mirror shared-py.
export const ClassifyRequestSchema = z.object({
  legalName: z.string().max(256).nullish(),
  taxId: z.string().max(32).nullish(),
  npi: z.string().max(32).nullish(),
  dea: z.string().max(32).nullish(),
  gln: z.string().max(32).nullish(),
  hin: z.string().max(32).nullish(),
  stateLicenseNumber: z.string().max(64).nullish(),
  specialty: z.string().max(128).nullish(),
  practiceTypeHint: z.string().max(128).nullish(),
  freeTextDescription: z.string().max(2000).nullish(),
});
export type ClassifyRequest = z.infer<typeof ClassifyRequestSchema>;

export const ClassifyResponseSchema = z.object({
  archetype: ArchetypeEnum.nullish(),
  confidence: ClassificationConfidence,
  reasoning: z.string(),
  candidates: z.array(ArchetypeEnum).default([]),
  clarifyingQuestion: z.string().nullish(),
});
export type ClassifyResponse = z.infer<typeof ClassifyResponseSchema>;

// B1.9 internal McKesson reviewer actions. Discriminated union on
// `actionType` mirrors the shared-py InternalActionRequest — Pydantic
// rejects a missing `note` (or `verificationId` for override) at the
// 422 boundary so the FE doesn't need to branch its error handling.
export const InternalActionTypeEnum = z.enum([
  "approve",
  "request_info",
  "place_hold",
  "override_warning",
]);
export type InternalActionType = z.infer<typeof InternalActionTypeEnum>;

export const ApproveActionSchema = z.object({
  actionType: z.literal("approve"),
  note: z.string().max(2000).nullish(),
});
export type ApproveAction = z.infer<typeof ApproveActionSchema>;

export const RequestInfoActionSchema = z.object({
  actionType: z.literal("request_info"),
  note: z.string().min(1).max(2000),
});
export type RequestInfoAction = z.infer<typeof RequestInfoActionSchema>;

export const PlaceHoldActionSchema = z.object({
  actionType: z.literal("place_hold"),
  note: z.string().min(1).max(2000),
});
export type PlaceHoldAction = z.infer<typeof PlaceHoldActionSchema>;

export const OverrideWarningActionSchema = z.object({
  actionType: z.literal("override_warning"),
  note: z.string().min(1).max(2000),
  verificationId: z.string().min(1).max(64),
});
export type OverrideWarningAction = z.infer<typeof OverrideWarningActionSchema>;

export const InternalActionRequestSchema = z.discriminatedUnion("actionType", [
  ApproveActionSchema,
  RequestInfoActionSchema,
  PlaceHoldActionSchema,
  OverrideWarningActionSchema,
]);
export type InternalActionRequest = z.infer<typeof InternalActionRequestSchema>;

// Server-side audit log entry. Not surfaced over the wire — there's no
// GET /actions endpoint — but parity with shared-py keeps the contract
// drift checker happy and lets the FE share types if a future read
// surface lands.
export const ActionAuditEntrySchema = z.object({
  actionType: InternalActionTypeEnum,
  note: z.string().nullish(),
  verificationId: z.string().nullish(),
  actorUserId: z.string(),
  appliedAt: z.string(),
});
export type ActionAuditEntry = z.infer<typeof ActionAuditEntrySchema>;
