import { z } from "zod";
import { StaffRoleEnum, type StaffRole } from "./staff.js";

// Command Center work queue (bff-internal GET /api/queue, /api/cases/*, /api/notifications).
// Mirrors the queue models in onboard-schemas (shared_api/schemas.py). The BFF decides which
// cases a role sees and each case's next action; the web app summarises and filters them, so
// every number on the dashboard comes from the rows it leads to.

// Roles with a My Queue dashboard (QUEUE_STAFF_ROLES). Admin manages roles elsewhere.
export const QUEUE_STAFF_ROLES: readonly StaffRole[] = StaffRoleEnum.options.filter(
  (r) => r !== "portal.admin",
);

export const CaseStatusEnum = z.enum([
  "ready_for_review",
  "in_progress",
  "waiting_on_customer",
  "with_credit",
  "credit_info_requested",
  "with_gpo",
  "with_mdm",
  "returned",
  "complete",
  "declined",
]);
export type CaseStatus = z.infer<typeof CaseStatusEnum>;

export const CASE_STATUS_LABELS: Record<CaseStatus, string> = {
  ready_for_review: "Ready for Review",
  in_progress: "In Progress",
  waiting_on_customer: "Waiting on Customer",
  with_credit: "In Credit Review",
  credit_info_requested: "Credit Needs Info",
  with_gpo: "In GPO Enrollment",
  with_mdm: "In MDM Setup",
  returned: "Returned",
  complete: "Completed",
  declined: "Credit Declined",
};

export const CaseHealthEnum = z.enum(["on_track", "at_risk", "overdue"]);
export type CaseHealth = z.infer<typeof CaseHealthEnum>;

export const CASE_HEALTH_LABELS: Record<CaseHealth, string> = {
  on_track: "On Track",
  at_risk: "At Risk",
  overdue: "Overdue",
};

export const CasePriorityEnum = z.enum(["high", "standard"]);
export type CasePriority = z.infer<typeof CasePriorityEnum>;

export const CASE_PRIORITY_LABELS: Record<CasePriority, string> = {
  high: "High",
  standard: "Standard",
};

export const WorkFunctionEnum = z.enum([
  "customer",
  "onboarding",
  "sales",
  "credit",
  "gpo",
  "mdm",
  "tech",
]);
export type WorkFunction = z.infer<typeof WorkFunctionEnum>;

export const WORK_FUNCTION_LABELS: Record<WorkFunction, string> = {
  customer: "Customer",
  onboarding: "Onboarding",
  sales: "Sales",
  credit: "Credit",
  gpo: "GPO",
  mdm: "MDM",
  tech: "Tech",
};

export const WaitingOnPartyEnum = z.enum(["customer", "mckesson", "nobody"]);
export type WaitingOnParty = z.infer<typeof WaitingOnPartyEnum>;

export const FunctionProgressStateEnum = z.enum(["ok", "at_risk", "blocked"]);
export type FunctionProgressState = z.infer<typeof FunctionProgressStateEnum>;

export const PacketStatusEnum = z.enum(["not_sent", "sent", "received", "completed"]);
export type PacketStatus = z.infer<typeof PacketStatusEnum>;

export const PACKET_STATUS_LABELS: Record<PacketStatus, string> = {
  not_sent: "Not sent",
  sent: "Sent",
  received: "Received",
  completed: "Completed",
};

export const CaseOutcomeEnum = z.enum(["completed", "declined", "cancelled"]);
export type CaseOutcome = z.infer<typeof CaseOutcomeEnum>;

export const CASE_OUTCOME_LABELS: Record<CaseOutcome, string> = {
  completed: "Completed",
  declined: "Credit declined",
  cancelled: "Cancelled",
};

export const CaseActionEnum = z.enum(["assign_owner", "release"]);
export type CaseAction = z.infer<typeof CaseActionEnum>;

export const QueueTabEnum = z.enum([
  "my_queue",
  "all_onboarding",
  "archived",
  "team_overview",
  "incoming",
  "credit_queue",
  "gpo_queue",
  "start_onboarding",
  "pending",
  "mdm_queue",
]);
export type QueueTab = z.infer<typeof QueueTabEnum>;

export const QueueStaffMemberSchema = z.object({
  id: z.string(),
  name: z.string(),
  openCases: z.number().int().nullable().optional(),
});
export type QueueStaffMember = z.infer<typeof QueueStaffMemberSchema>;

export const CaseBlockerSchema = z.object({ team: WorkFunctionEnum, text: z.string() });
export type CaseBlocker = z.infer<typeof CaseBlockerSchema>;

export const CaseStageSchema = z.object({
  key: z.string(),
  label: z.string(),
  description: z.string(),
});
export type CaseStage = z.infer<typeof CaseStageSchema>;

export const FunctionProgressSchema = z.object({
  function: WorkFunctionEnum,
  percent: z.number().int().min(0).max(100),
  state: FunctionProgressStateEnum,
});
export type FunctionProgress = z.infer<typeof FunctionProgressSchema>;

export const ManufacturerPacketSchema = z.object({
  manufacturer: z.string(),
  status: PacketStatusEnum,
});
export type ManufacturerPacket = z.infer<typeof ManufacturerPacketSchema>;

export const DataPackageSchema = z.object({
  fields: z.number().int(),
  documentsReceived: z.number().int(),
  documentsTotal: z.number().int(),
});
export type DataPackage = z.infer<typeof DataPackageSchema>;

export const WaitingOnSchema = z.object({
  party: WaitingOnPartyEnum,
  team: WorkFunctionEnum.nullable().optional(),
  label: z.string(),
});
export type WaitingOn = z.infer<typeof WaitingOnSchema>;

export const NextActionSchema = z.object({
  label: z.string(),
  ownerLabel: z.string(),
  mine: z.boolean(),
});
export type NextAction = z.infer<typeof NextActionSchema>;

const isoDate = z.string().regex(/^\d{4}-\d{2}-\d{2}$/);

export const QueueCaseSchema = z.object({
  id: z.string(),
  caseNumber: z.string(),
  practice: z.string(),
  specialty: z.string(),
  priority: CasePriorityEnum,
  estimatedValue: z.number(),
  owner: QueueStaffMemberSchema.nullable().optional(),
  ownerIsMe: z.boolean().default(false),
  reassigned: z.boolean().default(false),
  // The sales rep's name; null when the case system does not know the rep.
  salesRep: z.string().nullable().optional(),
  status: CaseStatusEnum,
  health: CaseHealthEnum,
  slaPaused: z.boolean().default(false),
  // Null until the case has a go-live date.
  goLiveDate: isoDate.nullable().optional(),
  // When the case's next action is due; null when nothing on the case is dated.
  nextActionDate: isoDate.nullable().optional(),
  daysInQueue: z.number().int(),
  progress: z.number().int().min(0).max(100),
  functionProgress: z.array(FunctionProgressSchema),
  blocker: CaseBlockerSchema.nullable().optional(),
  stalled: z.boolean().default(false),
  openIssueCount: z.number().int().default(0),
  overdueIssue: z.boolean().default(false),
  otherIssues: z.array(z.string()).default([]),
  waitingOn: WaitingOnSchema,
  nextAction: NextActionSchema,
  stage: CaseStageSchema.nullable().optional(),
  packets: z.array(ManufacturerPacketSchema).default([]),
  releaseIssueCount: z.number().int().default(0),
  dataPackage: DataPackageSchema.nullable().optional(),
  outcome: CaseOutcomeEnum.nullable().optional(),
  closedOn: isoDate.nullable().optional(),
  // An action this app does not know (a newer server) is dropped, not fatal.
  actions: z
    .array(z.string())
    .default([])
    .transform((a) => a.filter((x): x is CaseAction => CaseActionEnum.safeParse(x).success)),
  // Who this case may be assigned to (ids from the queue's `assignees`), decided by the server:
  // empty unless the caller may assign its owner.
  assigneeIds: z.array(z.string()).default([]),
});
export type QueueCase = z.infer<typeof QueueCaseSchema>;

export const IncomingPracticeSchema = z.object({
  id: z.string(),
  practice: z.string(),
  ownerName: z.string().nullable().optional(),
  size: z.string(),
  expectedArrival: isoDate,
  salesRep: z.string(),
  priority: CasePriorityEnum,
  estimatedValue: z.number(),
});
export type IncomingPractice = z.infer<typeof IncomingPracticeSchema>;

export const QueueTabViewSchema = z.object({ id: QueueTabEnum, caseIds: z.array(z.string()) });
export type QueueTabView = z.infer<typeof QueueTabViewSchema>;

export const QueueSourceStatusSchema = z.object({
  stale: z.boolean().default(false),
  lastSyncedAt: z.string().nullable().optional(),
});
export type QueueSourceStatus = z.infer<typeof QueueSourceStatusSchema>;

export const RoleQueueResponseSchema = z.object({
  role: StaffRoleEnum,
  me: QueueStaffMemberSchema,
  generatedAt: z.string(),
  tabs: z.array(QueueTabViewSchema),
  cases: z.array(QueueCaseSchema),
  incoming: z.array(IncomingPracticeSchema).default([]),
  assignees: z.array(QueueStaffMemberSchema).default([]),
  // Credit only: cases Credit declined in the last 30 days (they leave the queue).
  declinedRecently: z.number().int().default(0),
  source: QueueSourceStatusSchema,
});
export type RoleQueueResponse = z.infer<typeof RoleQueueResponseSchema>;

export const AssignCaseRequestSchema = z.object({ ownerId: z.string().min(1).max(64) });
export type AssignCaseRequest = z.infer<typeof AssignCaseRequestSchema>;

export const CaseActionResultSchema = z.object({
  caseId: z.string(),
  ownerId: z.string().nullish(),
});
export type CaseActionResult = z.infer<typeof CaseActionResultSchema>;

export const StaffNotificationSchema = z.object({
  id: z.string(),
  caseId: z.string(),
  text: z.string(),
  createdAt: z.string(),
  read: z.boolean(),
  actionLabel: z.string(),
});
export type StaffNotification = z.infer<typeof StaffNotificationSchema>;

export const StaffNotificationsResponseSchema = z.object({
  items: z.array(StaffNotificationSchema),
  unread: z.number().int(),
});
export type StaffNotificationsResponse = z.infer<typeof StaffNotificationsResponseSchema>;

export const MarkNotificationsReadRequestSchema = z.object({
  ids: z.array(z.string().min(1).max(128)).max(100),
});
export type MarkNotificationsReadRequest = z.infer<typeof MarkNotificationsReadRequestSchema>;
