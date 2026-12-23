import { z } from "zod";
import {
  QueueCaseSchema,
  QueueSourceStatusSchema,
  QueueStaffMemberSchema,
  WaitingOnPartyEnum,
  WorkFunctionEnum,
} from "./queue.js";
import { StaffRoleEnum } from "./staff.js";

// Command Center Case Details (bff-internal GET /api/cases/:caseId). Mirrors the Case Details
// models in onboard-schemas (shared_api/schemas.py). One case as the role it is opened in sees
// it: the BFF decides what that role may see, and a part the role does not get is left out (an
// empty list, or null).

/** The colour family of a status: the Pill tones of @mckesson/ui. */
export const CaseToneEnum = z.enum(["blue", "amber", "red", "teal", "gray"]);
export type CaseTone = z.infer<typeof CaseToneEnum>;

export const CaseProgressToneEnum = z.enum(["default", "amber", "red"]);
export type CaseProgressTone = z.infer<typeof CaseProgressToneEnum>;

export const CaseNoticeToneEnum = z.enum(["info", "warning", "error", "success"]);
export type CaseNoticeTone = z.infer<typeof CaseNoticeToneEnum>;

export const AttentionKindEnum = z.enum([
  "issue",
  "overdue_issue",
  "waiting_on_customer",
  "customer_access",
  "unassigned",
  "action",
  "declined",
  "waiting_on_team",
]);
export type AttentionKind = z.infer<typeof AttentionKindEnum>;

export const HandoffStepStateEnum = z.enum(["done", "current", "todo", "blocked"]);
export type HandoffStepState = z.infer<typeof HandoffStepStateEnum>;

export const HandoffStatusEnum = z.enum([
  "not_started",
  "in_progress",
  "complete",
  "blocked",
  "declined",
]);
export type HandoffStatus = z.infer<typeof HandoffStatusEnum>;

export const HANDOFF_STATUS_LABELS: Record<HandoffStatus, string> = {
  not_started: "Not started",
  in_progress: "In progress",
  complete: "Complete",
  blocked: "Blocked",
  declined: "Declined",
};

export const CustomerAccessStateEnum = z.enum([
  "active",
  "invited",
  "not_invited",
  "invitation_expired",
  "locked",
  "provisioning_failed",
  "signer_only",
]);
export type CustomerAccessState = z.infer<typeof CustomerAccessStateEnum>;

export const CUSTOMER_ACCESS_LABELS: Record<CustomerAccessState, string> = {
  active: "Active",
  invited: "Invited",
  not_invited: "Not invited",
  invitation_expired: "Invitation expired",
  locked: "Locked",
  provisioning_failed: "Provisioning failed",
  signer_only: "Signer only",
};

export const CaseNoticeSchema = z.object({
  tone: CaseNoticeToneEnum,
  title: z.string(),
  body: z.string(),
});
export type CaseNotice = z.infer<typeof CaseNoticeSchema>;

export const CaseNextStepSchema = z.object({
  title: z.string(),
  text: z.string().nullable().optional(),
  // The step is a task of the viewer's: the page links it to the Tasks page.
  hasTask: z.boolean().default(false),
});
export type CaseNextStep = z.infer<typeof CaseNextStepSchema>;

export const CaseWaitingSchema = z.object({
  party: WaitingOnPartyEnum,
  title: z.string(),
  days: z.number().int(),
  items: z.number().int().default(0),
  slaPaused: z.boolean().default(false),
  reason: z.string().nullable().optional(),
});
export type CaseWaiting = z.infer<typeof CaseWaitingSchema>;

export const CaseAttentionItemSchema = z.object({
  id: z.string(),
  kind: AttentionKindEnum,
  tone: CaseToneEnum,
  title: z.string(),
  detail: z.string().nullable().optional(),
  // The item the viewer's next step is about.
  next: z.boolean().default(false),
  // A task of the case answers it: the page links the item to the Tasks page.
  hasTask: z.boolean().default(false),
});
export type CaseAttentionItem = z.infer<typeof CaseAttentionItemSchema>;

export const CaseFunctionProgressSchema = z.object({
  function: WorkFunctionEnum,
  label: z.string(),
  percent: z.number().int().min(0).max(100),
  tone: CaseProgressToneEnum.default("default"),
  note: z.string().nullable().optional(),
});
export type CaseFunctionProgress = z.infer<typeof CaseFunctionProgressSchema>;

export const HandoffStepSchema = z.object({
  label: z.string(),
  state: HandoffStepStateEnum,
  note: z.string().nullable().optional(),
});
export type HandoffStep = z.infer<typeof HandoffStepSchema>;

export const HandoffCardSchema = z.object({
  function: WorkFunctionEnum,
  title: z.string(),
  status: HandoffStatusEnum,
  done: z.number().int(),
  total: z.number().int(),
  steps: z.array(HandoffStepSchema),
});
export type HandoffCard = z.infer<typeof HandoffCardSchema>;

// `email` and `phone`: how staff reach them (the Email and Call buttons). Sent only to the roles
// that see the customer's people.
export const CaseContactSchema = z.object({
  id: z.string(),
  name: z.string(),
  title: z.string().nullable().optional(),
  primary: z.boolean().default(false),
  access: CustomerAccessStateEnum,
  accessDetail: z.string().nullable().optional(),
  lastActivity: z.string().nullable().optional(),
  email: z.string().max(254).nullable().optional(),
  phone: z.string().max(32).nullable().optional(),
});
export type CaseContact = z.infer<typeof CaseContactSchema>;

export const CaseDatesSchema = z.object({
  createdOn: z.string().regex(/^\d{4}-\d{2}-\d{2}$/),
  daysWithTeam: z.number().int(),
  slaNote: z.string(),
  lastUpdatedAt: z.string().nullable().optional(),
  lastUpdatedBy: z.string().nullable().optional(),
});
export type CaseDates = z.infer<typeof CaseDatesSchema>;

// `value` null: not created yet. `url` null: no link to open.
export const CaseRecordLinkSchema = z.object({
  label: z.string(),
  value: z.string().nullable().optional(),
  url: z.string().nullable().optional(),
});
export type CaseRecordLink = z.infer<typeof CaseRecordLinkSchema>;

export const CaseActivityEntrySchema = z.object({
  id: z.string(),
  at: z.string(),
  actor: z.string(),
  text: z.string(),
});
export type CaseActivityEntry = z.infer<typeof CaseActivityEntrySchema>;

// ── Review & release (Sales, while the case waits for its release) ───────────────────────────

export const ReleaseCheckEnum = z.enum(["match", "differs", "resolved", "overridden"]);
export type ReleaseCheck = z.infer<typeof ReleaseCheckEnum>;

export const RELEASE_CHECK_LABELS: Record<ReleaseCheck, string> = {
  match: "Match",
  differs: "Differs",
  resolved: "Resolved",
  overridden: "Overridden",
};

export const ReleaseFieldSchema = z.object({
  label: z.string(),
  opportunity: z.string(),
  external: z.string(),
  /** Where the other value came from ("LexisNexis", "NPI registry"). */
  source: z.string(),
  check: ReleaseCheckEnum,
});
export type ReleaseField = z.infer<typeof ReleaseFieldSchema>;

/** A difference Sales should look at before releasing. It does not stop a release. */
export const ReleaseIssueSchema = z.object({
  id: z.string(),
  field: z.string(),
  text: z.string(),
  opportunity: z.string(),
  external: z.string(),
  source: z.string(),
  settled: ReleaseCheckEnum.nullable().optional(),
  note: z.string().nullable().optional(),
});
export type ReleaseIssue = z.infer<typeof ReleaseIssueSchema>;

export const ReleaseConfigItemSchema = z.object({
  key: z.string(),
  label: z.string(),
  value: z.string(),
  options: z.array(z.string()),
});
export type ReleaseConfigItem = z.infer<typeof ReleaseConfigItemSchema>;

export const CaseReleaseReviewSchema = z.object({
  fields: z.array(ReleaseFieldSchema).default([]),
  issues: z.array(ReleaseIssueSchema).default([]),
  config: z.array(ReleaseConfigItemSchema).default([]),
  openIssues: z.number().int().default(0),
  /** The viewer may settle a difference and change the configuration. */
  canEdit: z.boolean().default(false),
  /** Who the invitation goes to on release. */
  contact: z.string().nullable().optional(),
});
export type CaseReleaseReview = z.infer<typeof CaseReleaseReviewSchema>;

export const SettleReleaseIssueRequestSchema = z.object({
  action: z.enum(["resolve", "override"]),
  use: z.enum(["opportunity", "external"]).optional(),
  note: z.string().max(1000).optional(),
});
export type SettleReleaseIssueRequest = z.infer<typeof SettleReleaseIssueRequestSchema>;

export const ChangeReleaseConfigRequestSchema = z.object({
  value: z.string().min(1).max(120),
  reason: z.string().min(1).max(1000),
});
export type ChangeReleaseConfigRequest = z.infer<typeof ChangeReleaseConfigRequestSchema>;

export const CaseDetailResponseSchema = z.object({
  role: StaffRoleEnum,
  me: QueueStaffMemberSchema,
  generatedAt: z.string(),
  case: QueueCaseSchema,
  // Closed, or not the viewer's to work on: nothing on the page can be changed.
  readOnly: z.boolean().default(false),
  notices: z.array(CaseNoticeSchema).default([]),
  nextStep: CaseNextStepSchema.nullable().optional(),
  waiting: CaseWaitingSchema,
  attention: z.array(CaseAttentionItemSchema).default([]),
  functionProgress: z.array(CaseFunctionProgressSchema),
  handoff: z.array(HandoffCardSchema).default([]),
  // Null: this role does not see the customer's people.
  contacts: z.array(CaseContactSchema).nullable().optional(),
  dates: CaseDatesSchema,
  records: z.array(CaseRecordLinkSchema).default([]),
  recentActivity: z.array(CaseActivityEntrySchema).default([]),
  // Open tasks on the Tasks page (its navigation count). Null: no Tasks page.
  openTasks: z.number().int().nullable().optional(),
  /** Sales, on a case waiting for its release; null for everyone else. */
  releaseReview: CaseReleaseReviewSchema.nullable().optional(),
  source: QueueSourceStatusSchema,
});
export type CaseDetailResponse = z.infer<typeof CaseDetailResponseSchema>;

// ── Tasks (GET /api/cases/:caseId/tasks) ──────────────────────────────────────────────────────

/** A task's status, as the workflow engine keeps it. */
export const TaskStatusEnum = z.enum(["open", "in_progress", "done", "cancelled"]);
export type TaskStatus = z.infer<typeof TaskStatusEnum>;

export const CaseTaskAnswerSchema = z.object({
  status: z.string(),
  label: z.string(),
  requiresNote: z.boolean().default(false),
  askValues: z.array(z.string()).default([]),
  askOwner: z.boolean().default(false),
  // The answer ends the onboarding: it cannot be undone.
  endsCase: z.boolean().default(false),
});
export type CaseTaskAnswer = z.infer<typeof CaseTaskAnswerSchema>;

export const CaseTaskSchema = z.object({
  id: z.string(),
  title: z.string(),
  step: z.string().nullable().optional(),
  // The team the task is for, as people know it ("Sales", "Customer").
  team: z.string(),
  status: TaskStatusEnum,
  openQuestion: z.string().nullable().optional(),
  note: z.string().nullable().optional(),
  answers: z.array(CaseTaskAnswerSchema).default([]),
  canAnswer: z.boolean().default(false),
  outcome: z.string().nullable().optional(),
  completedBy: z.string().nullable().optional(),
  completedAt: z.string().nullable().optional(),
});
export type CaseTask = z.infer<typeof CaseTaskSchema>;

export const CaseTasksResponseSchema = z.object({
  role: StaffRoleEnum,
  readOnly: z.boolean().default(false),
  // A function role's own function (its tasks only); null: every team's.
  function: WorkFunctionEnum.nullable().optional(),
  open: z.array(CaseTaskSchema).default([]),
  completed: z.array(CaseTaskSchema).default([]),
  assignees: z.array(QueueStaffMemberSchema).default([]),
});
export type CaseTasksResponse = z.infer<typeof CaseTasksResponseSchema>;

/** The most values one answer carries (Python `AnswerTaskRequest.values`). */
export const TASK_VALUES_MAX = 20;

export const AnswerTaskRequestSchema = z.object({
  answer: z.string().min(1).max(60),
  note: z.string().max(1000).optional(),
  values: z
    .record(z.string().min(1).max(60), z.string().max(500))
    .refine((v) => Object.keys(v).length <= TASK_VALUES_MAX)
    .optional(),
  ownerId: z.string().min(1).max(64).optional(),
});
export type AnswerTaskRequest = z.infer<typeof AnswerTaskRequestSchema>;
