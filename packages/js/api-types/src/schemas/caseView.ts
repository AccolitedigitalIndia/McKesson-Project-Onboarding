import { z } from "zod";

// The department case view and the templates an administrator edits (workflow-runner
// `routes/case_views.py`, through bff-internal `/workflow/...`).

export const CaseViewFieldSchema = z.object({
  key: z.string(),
  label: z.string(),
  data_type: z.string(),
});
export type CaseViewField = z.infer<typeof CaseViewFieldSchema>;

export const CaseViewTemplateSchema = z.object({
  code: z.string(),
  version_no: z.number().int(),
  status: z.enum(["draft", "published", "superseded"]),
  name: z.string(),
  department: z.string().nullable(),
  header_fields: z.array(z.string()),
  fields: z.array(CaseViewFieldSchema),
});
export type CaseViewTemplate = z.infer<typeof CaseViewTemplateSchema>;

export const CaseViewSummarySchema = z.object({
  code: z.string(),
  name: z.string(),
  department: z.string().nullable(),
  published_version: z.number().int().nullable(),
  has_draft: z.boolean(),
});
export type CaseViewSummary = z.infer<typeof CaseViewSummarySchema>;

export const CaseViewDetailSchema = z.object({
  code: z.string(),
  published: CaseViewTemplateSchema.nullable(),
  draft: CaseViewTemplateSchema.nullable(),
  roles: z.array(z.string()),
  header_options: z.array(z.string()),
  addable_fields: z.array(CaseViewFieldSchema),
});
export type CaseViewDetail = z.infer<typeof CaseViewDetailSchema>;

export const CaseViewDraftInputSchema = z.object({
  name: z.string().min(1).max(120),
  header_fields: z.array(z.string()),
  fields: z.array(z.string()),
});
export type CaseViewDraftInput = z.infer<typeof CaseViewDraftInputSchema>;

// What Step 1 produced for a case (workflow-runner `case_detail.py`): full mode only. It carries no
// lookup value and no contact email: only whether each lookup answered, and field NAMES.
export const LookupSummarySchema = z.object({
  source: z.enum(["npi", "hibcc", "lexisnexis"]),
  answered: z.boolean(),
  not_enriched: z.boolean(),
  matched: z.boolean().nullable(),
});
export type LookupSummary = z.infer<typeof LookupSummarySchema>;

export const OverrideNoteSchema = z.object({
  task_id: z.string().uuid(),
  title: z.string(),
  outcome: z.string().nullable(),
  note: z.string().nullable(),
  by: z.string().nullable(),
  at: z.string().nullable(),
});
export type OverrideNote = z.infer<typeof OverrideNoteSchema>;

// The edge of Step 1 (workflow-runner `case_boundaries.py`, MPL-1067). A changed value is shown only
// for a numeric or yes/no field; every other field shows its name, version and time. The handoff
// lists field NAMES, never values.
export const ValueChangeSchema = z.object({
  field: z.string(),
  version_no: z.number().int(),
  at: z.string(),
  source: z.string().nullable(),
  old_value: z.string().nullable().default(null),
  new_value: z.string().nullable().default(null),
});
export type ValueChange = z.infer<typeof ValueChangeSchema>;

export const StatusStepSchema = z.object({
  from_status: z.string().nullable(),
  to_status: z.string(),
  at: z.string(),
});
export type StatusStep = z.infer<typeof StatusStepSchema>;

export const ClockEventSchema = z.object({
  milestone: z.string(),
  effect: z.enum(["start", "pause", "stop"]),
  at: z.string(),
});
export type ClockEvent = z.infer<typeof ClockEventSchema>;

// The Step 1 clock is recorded only: no target, no SLA status.
export const ClockDetailSchema = z.object({
  clock: z.string().default("step1_time"),
  state: z.enum(["not_started", "running", "paused", "stopped"]).default("not_started"),
  started_at: z.string().nullable().default(null),
  stopped_at: z.string().nullable().default(null),
  waited_seconds: z.number().int().default(0),
  active_seconds: z.number().int().default(0),
  events: z.array(ClockEventSchema).default([]),
});
export type ClockDetail = z.infer<typeof ClockDetailSchema>;

export const HandoffSchema = z.object({
  released_at: z.string().nullable(),
  fields: z.array(z.string()),
  identifiers: z.array(z.string()),
  accounts: z.number().int(),
});
export type Handoff = z.infer<typeof HandoffSchema>;

export const CaseDetailSchema = z.object({
  status: z.string(),
  status_reason: z.string().nullable().default(null),
  status_note: z.string().nullable().default(null),
  owner_user_uid: z.string().uuid().nullable().default(null),
  released: z.boolean(),
  readiness: z.enum(["ready", "missing_fields", "not_enriched", "pending"]),
  missing_fields: z.array(z.string()).default([]),
  conflicting_fields: z.array(z.string()).default([]),
  hin: z.string().nullable().default(null),
  lookups: z.array(LookupSummarySchema).default([]),
  notes: z.array(OverrideNoteSchema).default([]),
  changes: z.array(ValueChangeSchema).default([]),
  status_history: z.array(StatusStepSchema).default([]),
  clock: ClockDetailSchema.default({}),
  handoff: HandoffSchema.nullable().default(null),
});
export type CaseDetail = z.infer<typeof CaseDetailSchema>;

// `GET /workflow/cases/:id/view`: "department" carries the fields of the caller's template; "full"
// means the caller shows the whole case.
export const CaseViewSchema = z.object({
  mode: z.enum(["department", "full"]),
  case_id: z.string(),
  template_code: z.string().nullable().optional(),
  header: z.record(z.string(), z.unknown()),
  fields: z.array(
    z.object({
      key: z.string(),
      label: z.string(),
      data_type: z.string(),
      value: z.unknown(),
    }),
  ),
  // full mode only
  detail: CaseDetailSchema.nullable().optional(),
});
export type CaseView = z.infer<typeof CaseViewSchema>;

// The error body of the case view routes (the standard envelope's code, when present).
export const CaseViewErrorSchema = z.object({
  error: z.object({ code: z.string(), message: z.string() }),
});
