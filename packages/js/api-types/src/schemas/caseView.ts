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
});
export type CaseView = z.infer<typeof CaseViewSchema>;

// The error body of the case view routes (the standard envelope's code, when present).
export const CaseViewErrorSchema = z.object({
  error: z.object({ code: z.string(), message: z.string() }),
});
