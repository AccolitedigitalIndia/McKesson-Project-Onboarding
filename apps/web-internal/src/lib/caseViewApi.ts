/**
 * The case view templates (administrators only): list them, read one with its draft, save a draft
 * and publish it. bff-internal passes these through to the workflow runner at /workflow/case-views,
 * after checking `roles.manage`; the server decides, the page only asks.
 */

import {
  API_PATHS,
  CaseViewDetailSchema,
  CaseViewErrorSchema,
  CaseViewSummarySchema,
  CaseViewTemplateSchema,
  type CaseViewDetail,
  type CaseViewDraftInput,
  type CaseViewSummary,
  type CaseViewTemplate,
} from "@mckesson/api-types";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

/** A refused or failed call: the HTTP status and, when the runner gave one, its error code. */
export class CaseViewError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | null,
  ) {
    super(`HTTP ${status}`);
  }
}

async function failure(response: Response): Promise<CaseViewError> {
  let code: string | null = null;
  try {
    const parsed = CaseViewErrorSchema.safeParse(await response.json());
    if (parsed.success) code = parsed.data.error.code;
  } catch {
    // No JSON body: the status alone says what happened.
  }
  return new CaseViewError(response.status, code);
}

async function send<T>(
  url: string,
  schema: { parse(data: unknown): T },
  init?: { method: string; body?: unknown },
): Promise<T> {
  const response = await fetch(url, {
    method: init?.method ?? "GET",
    credentials: "include",
    headers: init?.body === undefined ? undefined : { "Content-Type": "application/json" },
    body: init?.body === undefined ? undefined : JSON.stringify(init.body),
  });
  if (!response.ok) throw await failure(response);
  return schema.parse(await response.json());
}

const at = (path: string, code: string) => path.replace(":code", encodeURIComponent(code));

export const CASE_VIEW_KEYS = {
  all: ["admin", "case-views"] as const,
  one: (code: string) => ["admin", "case-views", code] as const,
};

export function useCaseViews() {
  return useQuery({
    queryKey: CASE_VIEW_KEYS.all,
    queryFn: (): Promise<CaseViewSummary[]> =>
      send(API_PATHS.staffCaseViews, CaseViewSummarySchema.array()),
  });
}

export function useCaseViewDetail(code: string | null) {
  return useQuery({
    queryKey: CASE_VIEW_KEYS.one(code ?? ""),
    enabled: code !== null,
    queryFn: (): Promise<CaseViewDetail> =>
      send(at(API_PATHS.staffCaseViewTemplate, code ?? ""), CaseViewDetailSchema),
  });
}

// A save or a publish changes the template and the list (the "has a draft" mark).
function useRefresh() {
  const client = useQueryClient();
  return (code: string) => {
    void client.invalidateQueries({ queryKey: CASE_VIEW_KEYS.one(code) });
    void client.invalidateQueries({ queryKey: CASE_VIEW_KEYS.all });
  };
}

export function useSaveDraft(code: string) {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (input: CaseViewDraftInput): Promise<CaseViewTemplate> =>
      send(at(API_PATHS.staffCaseViewDraft, code), CaseViewTemplateSchema, {
        method: "PUT",
        body: input,
      }),
    onSuccess: () => refresh(code),
  });
}

export function usePublish(code: string) {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (): Promise<CaseViewTemplate> =>
      send(at(API_PATHS.staffCaseViewPublish, code), CaseViewTemplateSchema, { method: "POST" }),
    onSuccess: () => refresh(code),
  });
}
