import { z } from "zod";

// The Workflow Test Console (staff app, Admin section): what the workflow runner answers through
// bff-internal's proxy (`/wfr/**`). Mirrors services/mckesson-onboard-workflow-runner
// `app/console/schemas.py` and the task, event, document, staff and outbox routes it calls.
// A development and test tool: it is off unless the BFF and the worker both switch it on.

// An optional field of the runner's answer uses `.default(...)`: absent gives the default, but a
// value of the wrong type fails the parse, so a contract change shows up as an error instead of
// being hidden behind a default (`.catch` would swallow it).
const DateTime = z.string();

export const WfWorkflowItemSchema = z.object({
  onboarding_id: z.string(),
  opportunity_id: z.string(),
  label: z.string(),
  customer_name: z.string().nullable().default(null),
  status: z.string(),
  started_at: DateTime,
  customer_type: z.string(),
  workflow: z.string(),
  version_no: z.number().int(),
  trashed: z.boolean().default(false),
});
export type WfWorkflowItem = z.infer<typeof WfWorkflowItemSchema>;

const NeedSchema = z.object({ kind: z.string(), key: z.string(), outcomes: z.array(z.string()) });
const BlockerSchema = z.object({
  label: z.string(),
  kind: z.string(),
  unmet_facts: z.array(z.string()),
  needs: z.array(NeedSchema),
});
export const WfStepSchema = z.object({
  code: z.string(),
  name: z.string(),
  scope: z.string(),
  who: z.array(z.string()),
  state: z.string(),
  blockers: z.array(BlockerSchema),
});

export const WfStepInstanceSchema = z.object({
  code: z.string(),
  name: z.string(),
  status: z.string(),
  run_no: z.number().int(),
  waiting_on: z.array(z.string()),
  started_at: DateTime.nullable(),
  done_at: DateTime.nullable(),
  mocks: z.array(z.string()).default([]),
});
export type WfStepInstance = z.infer<typeof WfStepInstanceSchema>;

export const WfActionQueuedSchema = z.object({
  action_id: z.string(),
  description: z.string().default(""),
  error: z.string().nullable().default(null),
  step: z.string().nullable(),
  action_type: z.string(),
  what: z.string().nullable(),
  goes_to: z.string().nullable(),
  status: z.string(),
  progress: z.string().default(""),
  mock: z.string().nullable().default(null),
  created_at: DateTime,
});
export type WfActionQueued = z.infer<typeof WfActionQueuedSchema>;

export const WfExpectedEventSchema = z.object({
  event_type: z.string(),
  status: z.string().nullable(),
  description: z.string().nullable(),
  sends_values: z.boolean(),
  sends_identifiers: z.boolean(),
  for_steps: z.array(z.string()),
  for_needs: z.array(z.string()),
  values_template: z.record(z.string(), z.unknown()),
  identifiers_template: z.record(z.string(), z.string()),
});
export type WfExpectedEvent = z.infer<typeof WfExpectedEventSchema>;

export const WfRequiredDocumentSchema = z.object({
  key: z.string(),
  name: z.string(),
  status: z.string(),
  needed_by: z.array(z.string()).default([]),
});

export const WfScheduledEventSchema = z.object({
  event_type: z.string(),
  due_at: DateTime,
  status: z.string(),
  delivered_at: DateTime.nullable().default(null),
  scheduled_by: z.string().nullable().default(null),
});

export const WfWorkflowDetailSchema = z.object({
  onboarding_id: z.string(),
  opportunity_id: z.string(),
  tenant_code: z.string(),
  status: z.string(),
  owning_tenant: z.string(),
  started_at: DateTime,
  completed_at: DateTime.nullable().default(null),
  trashed_at: DateTime.nullable().default(null),
  customer_type: z.string(),
  workflow: z.string(),
  version_no: z.number().int(),
  snapshot_sha256: z.string(),
  snapshot_ok: z.boolean(),
  step_instances: z.array(WfStepInstanceSchema),
  actions_queued: z.array(WfActionQueuedSchema),
  steps: z.array(WfStepSchema),
  facts: z.record(z.string(), z.boolean()),
  expected_events: z.array(WfExpectedEventSchema),
  required_documents: z.array(WfRequiredDocumentSchema).default([]),
  scheduled_events: z.array(WfScheduledEventSchema).default([]),
});
export type WfWorkflowDetail = z.infer<typeof WfWorkflowDetailSchema>;

export const WfEventTypeSchema = z.object({
  event_type: z.string(),
  source_system: z.string(),
  description: z.string().nullable(),
  statuses: z.array(z.string()).nullable(),
  actions: z.array(z.string()),
});

export const WfStartOptionsSchema = z.object({
  event_type: z.string().nullable(),
  customer_types: z.array(z.string()),
});
export type WfStartOptions = z.infer<typeof WfStartOptionsSchema>;

export const WfSalesforceIdCheckSchema = z.object({
  id: z.string(),
  kind: z.enum(["customer", "account", "new"]),
  name: z.string().nullable().default(null),
  opportunity_id: z.string().nullable().default(null),
  onboardings: z.number().int().default(0),
});
export type WfSalesforceIdCheck = z.infer<typeof WfSalesforceIdCheckSchema>;

export const WfCustomerNameCheckSchema = z.object({
  name: z.string(),
  taken: z.boolean(),
});
export type WfCustomerNameCheck = z.infer<typeof WfCustomerNameCheckSchema>;

export const WfTenantCodePreviewSchema = z.object({
  opportunity_id: z.string(),
  tenant_code: z.string(),
  simulated_hibcc_finds_a_hin: z.boolean(),
});
export type WfTenantCodePreview = z.infer<typeof WfTenantCodePreviewSchema>;

export const WfOutboxItemSchema = z.object({
  action_id: z.string(),
  description: z.string().default(""),
  opportunity_id: z.string(),
  step: z.string().nullable(),
  action_type: z.string(),
  what: z.string().nullable(),
  goes_to: z.string().nullable(),
  status: z.string(),
  attempts: z.number().int(),
  error: z.string().nullable(),
  mock: z.string().nullable().default(null),
  created_at: DateTime,
  sent_at: DateTime.nullable(),
});
export type WfOutboxItem = z.infer<typeof WfOutboxItemSchema>;

export const WfInboxItemSchema = z.object({
  inbox_uid: z.string(),
  event_type: z.string(),
  status: z.string(),
  attempts: z.number().int(),
  last_error: z.string().nullable(),
  received_at: DateTime,
  opportunity_id: z.string().nullable(),
  description: z.string().nullable().default(null),
  actions: z.array(z.string()).default([]),
  action_codes: z.array(z.string()).default([]),
  steps: z.array(z.string()).default([]),
});
export type WfInboxItem = z.infer<typeof WfInboxItemSchema>;

// A task (the worker's `GET /tasks`): the person's queue, and the tasks that stand in for an
// outside system ("needs your choice").
export const WfAnswerOptionSchema = z.object({
  status: z.string(),
  label: z.string(),
  ask_identifiers: z.array(z.string()).default([]),
  requires_note: z.boolean().default(false),
  ask_values: z.array(z.string()).default([]),
  ask_owner: z.boolean().default(false),
  owner_role: z.string().nullable().default(null),
  // the result field a person may give the data received from the system for (a lookup)
  ask_data: z.string().nullable().default(null),
});
export type WfAnswerOption = z.infer<typeof WfAnswerOptionSchema>;

export const WfTaskSchema = z.object({
  task_id: z.string(),
  onboarding_id: z.string(),
  opportunity_id: z.string(),
  step: z.string().nullable(),
  role: z.string().nullable().default(null),
  user_type: z.string().nullable().default(null),
  simulated: z.boolean().default(false),
  title: z.string(),
  context: z.record(z.string(), z.unknown()).default({}),
  open_question: z.string().nullable().default(null),
  status: z.string(),
  completion_event_type: z.string().nullable(),
  asks_identifiers: z.array(z.string()).default([]),
  asks_values: z.array(z.string()).default([]),
  answer_options: z.array(WfAnswerOptionSchema).default([]),
  // the note written when the task was completed (an override reason, a cancel's words)
  note: z.string().nullable().default(null),
});
export type WfTask = z.infer<typeof WfTaskSchema>;

export const WfEventAcceptedSchema = z.object({
  inbox_uid: z.string(),
  status: z.string(),
  onboarding_case_uid: z.string().nullable(),
  started: z.boolean(),
});
export type WfEventAccepted = z.infer<typeof WfEventAcceptedSchema>;

export const WfApprovedSchema = z.object({ event: WfEventAcceptedSchema.nullable().default(null) });

export const WfUploadedSchema = z.object({
  version_no: z.number().int(),
  scan: z.string(),
});

export const WfStaffSchema = z.object({ user_id: z.string(), display_name: z.string() });

export const WfConsoleErrorSchema = z.object({
  error: z.object({ message: z.string() }).optional(),
  detail: z.unknown().optional(),
});

// Lists, and the answer of the calls that only say "done".
export const WfWorkflowListSchema = z.array(WfWorkflowItemSchema);
export const WfTaskListSchema = z.array(WfTaskSchema);
export const WfInboxListSchema = z.array(WfInboxItemSchema);
export const WfOutboxListSchema = z.array(WfOutboxItemSchema);
export const WfStaffListSchema = z.array(WfStaffSchema);
export const WfOkSchema = z.object({}).passthrough();

// ---------------------------------------------------------------------------------------------
// The Configurator Engine tab: the workflow definition (draft -> validate -> approve -> publish).
// Mirrors `app/routes/configurator.py` and `ConfiguratorRepository.workflows()/version()`.

/** A JSON value the engine stores and the person edits as text (conditions, expressions). */
const JsonValue = z.unknown();

export const CfgVersionRefSchema = z.object({
  version_id: z.string(),
  version_no: z.number().int(),
  status: z.string(),
  published_at: z.string().nullable().default(null),
  is_current: z.boolean().default(false),
});

export const CfgWorkflowSchema = z.object({
  workflow_id: z.string(),
  workflow_key: z.string(),
  name: z.string().default(""),
  scope: z.string().nullable().default(null),
  versions: z.array(CfgVersionRefSchema),
});
export type CfgWorkflow = z.infer<typeof CfgWorkflowSchema>;
export const CfgWorkflowListSchema = z.array(CfgWorkflowSchema);

export const CfgDependencySchema = z.object({
  id: z.string(),
  label: z.string(),
  condition: JsonValue,
  is_material: z.boolean(),
  position: z.number().int(),
});
export type CfgDependency = z.infer<typeof CfgDependencySchema>;

export const CfgActionSchema = z.object({
  id: z.string(),
  position: z.number().int(),
  fires_when: z.string(),
  action_type: z.string(),
  adapter_operation: z.string().nullable().default(null),
  template: z.string().nullable().default(null),
  audience: z.string().nullable().default(null),
  params: z.record(z.string(), z.unknown()).default({}),
});
export type CfgAction = z.infer<typeof CfgActionSchema>;

export const CfgStepSchema = z.object({
  id: z.string(),
  code: z.string(),
  step_key: z.string().default(""),
  name: z.string(),
  scope: z.string().default(""),
  who: z.array(z.string()),
  done_when: JsonValue,
  enabled: z.boolean(),
  group_label: z.string().nullable().default(null),
  position: z.number().int(),
  description: z.string().nullable().default(null),
  documents: JsonValue,
  dependencies: z.array(CfgDependencySchema).default([]),
  actions: z.array(CfgActionSchema).default([]),
});
export type CfgStep = z.infer<typeof CfgStepSchema>;

export const CfgFactSchema = z.object({
  id: z.string(),
  fact_key: z.string(),
  label: z.string(),
  scope: z.string().default(""),
  expression: JsonValue,
  rule: z.string().nullable().default(null),
  description: z.string().nullable().default(null),
});
export type CfgFact = z.infer<typeof CfgFactSchema>;

export const CfgMilestoneSchema = z.object({
  id: z.string(),
  function_key: z.string(),
  function_label: z.string(),
  function_position: z.number().int().nullable().default(null),
  position: z.number().int(),
  milestone_key: z.string(),
  label: z.string(),
  fact_key: z.string(),
});
export type CfgMilestone = z.infer<typeof CfgMilestoneSchema>;

export const CfgVersionSchema = z.object({
  version_id: z.string(),
  workflow_key: z.string(),
  name: z.string().default(""),
  version_no: z.number().int(),
  status: z.string(),
  approved_at: z.string().nullable().default(null),
  editable: z.boolean(),
  steps: z.array(CfgStepSchema),
  facts: z.array(CfgFactSchema),
  milestones: z.array(CfgMilestoneSchema).default([]),
});
export type CfgVersion = z.infer<typeof CfgVersionSchema>;

export const CfgDraftSchema = z.object({
  version_id: z.string(),
  version_no: z.number().int(),
  created: z.boolean(),
  // The service says which state the version is in; a draft is the only one that can be edited
  // (a version in review answers 409 `draft_in_review` instead of coming back here).
  status: z.enum(["draft", "in_review", "approved"]).optional(),
});
export type CfgDraft = z.infer<typeof CfgDraftSchema>;
export const CfgValidationSchema = z.object({
  valid: z.boolean(),
  problems: z.array(z.string()),
});
export const CfgChangedSchema = z.object({ id: z.string(), changed: z.array(z.string()) });
export const CfgMovedSchema = z.object({ version_id: z.string(), status: z.string() });
