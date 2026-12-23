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
