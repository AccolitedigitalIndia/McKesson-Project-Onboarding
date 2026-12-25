/**
 * The Workflow Test Console's calls. Everything goes to bff-internal's `/wfr/**` proxy,
 * which adds the worker's token and the tenant scope: the browser sends only its session cookie.
 * The proxy answers 404 where the console is switched off, and 403 to staff who may not use it.
 * Components never call fetch: they use these hooks.
 */

import {
  buildPath,
  CfgChangedSchema,
  CfgDraftSchema,
  CfgMovedSchema,
  CfgValidationSchema,
  CfgVersionSchema,
  CfgWorkflowListSchema,
  WF_CONSOLE_PATHS,
  WfApprovedSchema,
  WfEventAcceptedSchema,
  WfInboxListSchema,
  WfOutboxListSchema,
  WfCustomerNameCheckSchema,
  WfSalesforceIdCheckSchema,
  WfStaffListSchema,
  WfOkSchema,
  WfStartOptionsSchema,
  WfTaskListSchema,
  WfTenantCodePreviewSchema,
  WfUploadedSchema,
  WfWorkflowDetailSchema,
  WfWorkflowListSchema,
  HandoffReadinessSchema,
  type WfEventAccepted,
} from "@mckesson/api-types";
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useMemo } from "react";

/** A refused or failed call: the HTTP status and the message the worker (or the proxy) gave. */
export class ConsoleError extends Error {
  constructor(
    readonly status: number,
    message: string,
    /** The error code of the answer (`error.code`), when it had one: `draft_in_review` ... */
    readonly code?: string,
    /** The reference of the error envelope (`error.reference`): the number support finds the log line by. */
    readonly reference?: string,
  ) {
    super(message);
  }
}

/** 409 `draft_in_review`: the workflow has a version in review (or approved, waiting to be
 *  published): there is no draft to open until that one is published or sent back. */
export const isDraftInReview = (error: unknown): boolean =>
  error instanceof ConsoleError && error.status === 409 && error.code === "draft_in_review";

export const DRAFT_IN_REVIEW_TEXT =
  "This workflow already has a version in review; finish or reject it first.";

/** 404: the console is not switched on in this environment (the BFF or the worker says no). */
export const isNotEnabled = (error: unknown): boolean =>
  error instanceof ConsoleError && error.status === 404;

/** 401: the session is gone; the console sends the person to sign in again. */
export const isUnauthorized = (error: unknown): boolean =>
  error instanceof ConsoleError && error.status === 401;

/** Who an approval or an upload is recorded under when the runner cannot name the signed-in
 *  person itself. The runner and the proxy decide the real identity: this value is fixed, and
 *  nothing in the console lets a person edit it. */
const CONSOLE_ACTOR = "test-console";

// The parts of a validation error's `loc` that only say where in the request the field was.
const LOC_ROOTS = new Set(["body", "query", "path", "header", "cookie"]);

/** The text of a FastAPI `detail`: a plain string, or the list of validation errors
 *  (`[{ loc, msg }]`) of a 422, joined as "field: message". */
function detailText(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail)) return null;
  const parts = detail.flatMap((item: unknown): string[] => {
    if (typeof item === "string") return [item];
    if (!item || typeof item !== "object") return [];
    const { msg, loc } = item as { msg?: unknown; loc?: unknown };
    if (typeof msg !== "string") return [];
    const field = Array.isArray(loc)
      ? loc
          .filter(
            (part): part is string | number => typeof part === "string" || typeof part === "number",
          )
          .filter((part) => !LOC_ROOTS.has(String(part)))
          .join(".")
      : "";
    return [field ? `${field}: ${msg}` : msg];
  });
  return parts.length > 0 ? parts.join("; ") : null;
}

async function errorOf(
  response: Response,
): Promise<{ message: string; code?: string; reference?: string }> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === "object") {
      const { error, detail } = body as {
        error?: { message?: unknown; code?: unknown; reference?: unknown };
        detail?: unknown;
      };
      const code = typeof error?.code === "string" ? error.code : undefined;
      const reference = typeof error?.reference === "string" ? error.reference : undefined;
      if (typeof error?.message === "string") return { message: error.message, code, reference };
      // The configurator-service puts its code in `detail.code` (an object detail).
      const detailCode =
        detail && typeof detail === "object" && !Array.isArray(detail)
          ? (detail as { code?: unknown }).code
          : undefined;
      const detailMessage =
        detail && typeof detail === "object" && !Array.isArray(detail)
          ? (detail as { message?: unknown }).message
          : undefined;
      const text = detailText(detail) ?? (typeof detailMessage === "string" ? detailMessage : null);
      const found = code ?? (typeof detailCode === "string" ? detailCode : undefined);
      if (text !== null) return { message: text, code: found, reference };
      if (found !== undefined)
        return {
          message: response.statusText || `HTTP ${response.status}`,
          code: found,
          reference,
        };
    }
  } catch {
    // No JSON body: the status text says what happened.
  }
  return { message: response.statusText || `HTTP ${response.status}` };
}

async function send<T>(
  url: string,
  schema: { parse(data: unknown): T },
  init: { method?: "GET" | "POST" | "PATCH" | "DELETE"; body?: unknown } = {},
): Promise<T> {
  const response = await fetch(url, {
    method: init.method ?? "GET",
    credentials: "include",
    ...(init.body === undefined
      ? {}
      : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(init.body) }),
  });
  if (!response.ok) {
    const { message, code, reference } = await errorOf(response);
    throw new ConsoleError(response.status, message, code, reference);
  }
  return schema.parse(await response.json());
}

const withQuery = (url: string, params: Record<string, string | undefined>): string => {
  const query = Object.entries(params)
    .filter((entry): entry is [string, string] => entry[1] !== undefined && entry[1] !== "")
    .map(([key, value]) => `${key}=${encodeURIComponent(value)}`)
    .join("&");
  return query ? `${url}?${query}` : url;
};

// The cache is per person. Every console query key starts with the root below and then the
// subject (the signed-in person's email, given by ConsolePage through ConsoleSubjectContext), so
// another person's cached rows are unreachable by construction. Removing everything under the
// root (when the person changes, on a 401 and when the page closes) is only clean-up.
export const CONSOLE_KEY = ["wf-console"] as const;
export type ConsoleKey = readonly [(typeof CONSOLE_KEY)[0], string];

/** Who the console data belongs to: "" outside ConsolePage (the hooks' own tests). */
export const ConsoleSubjectContext = createContext("");

/** The key every console query of the signed-in person starts with. */
export function useConsoleKey(): ConsoleKey {
  const subject = useContext(ConsoleSubjectContext);
  return useMemo(() => [...CONSOLE_KEY, subject] as const, [subject]);
}

// The controller takes a moment to answer an event: refresh now and once more a little later,
// the way the old page reloaded a second or so after each action.
export const REFRESH_AGAIN_MS = 1500;

// Per QueryClient, so a person switch, another client or a test cannot touch another's timer.
const refreshTimers = new WeakMap<QueryClient, ReturnType<typeof setTimeout>>();
// Clients whose console page is closed: a send that finishes after the page closed must not arm
// a second refresh that outlives it. The page marks its client on mount and on close.
const closedClients = new WeakSet<QueryClient>();

export function setConsoleOpen(queryClient: QueryClient, open: boolean): void {
  if (open) closedClients.delete(queryClient);
  else closedClients.add(queryClient);
}

// The sign-in path of the page (set by useConsoleSession), per client. Calls that are not queries
// or mutations (the Salesforce id check) report a 401 through it, so they redirect like the rest.
const unauthorizedHandlers = new WeakMap<QueryClient, (error: unknown) => void>();

export function setUnauthorizedHandler(
  queryClient: QueryClient,
  handler: ((error: unknown) => void) | undefined,
): void {
  if (handler) unauthorizedHandlers.set(queryClient, handler);
  else unauthorizedHandlers.delete(queryClient);
}

/** Returns a function that sends the person to sign in when `error` is a 401 (and says whether
 *  it was one). */
export function useReportUnauthorized(): (error: unknown) => boolean {
  const queryClient = useQueryClient();
  return useCallback(
    (error: unknown) => {
      if (!isUnauthorized(error)) return false;
      unauthorizedHandlers.get(queryClient)?.(error);
      return true;
    },
    [queryClient],
  );
}

/** Stops the pending second refresh of this client (the console page calls it when it closes). */
export function cancelRefreshSoon(queryClient: QueryClient): void {
  const timer = refreshTimers.get(queryClient);
  if (timer !== undefined) clearTimeout(timer);
  refreshTimers.delete(queryClient);
}

export function refreshSoon(queryClient: QueryClient, key: readonly unknown[] = CONSOLE_KEY): void {
  void queryClient.invalidateQueries({ queryKey: key });
  cancelRefreshSoon(queryClient);
  if (closedClients.has(queryClient)) return;
  refreshTimers.set(
    queryClient,
    setTimeout(() => {
      refreshTimers.delete(queryClient);
      void queryClient.invalidateQueries({ queryKey: key });
    }, REFRESH_AGAIN_MS),
  );
}

export function useWorkflows(trashed: boolean) {
  const base = useConsoleKey();
  return useQuery({
    queryKey: [...base, "workflows", trashed] as const,
    queryFn: () =>
      send(
        withQuery(WF_CONSOLE_PATHS.cases, { trashed: trashed ? "true" : undefined }),
        WfWorkflowListSchema,
      ),
    retry: false,
    // The Workflows tab opens again after a start: its list is read again, not taken from the cache,
    // or a workflow started a moment ago is missing from it.
    refetchOnMount: "always",
  });
}

export function useWorkflowDetail(onboardingId: string | null) {
  const base = useConsoleKey();
  return useQuery({
    queryKey: [...base, "detail", onboardingId ?? ""] as const,
    enabled: onboardingId !== null,
    queryFn: () =>
      send(
        buildPath(WF_CONSOLE_PATHS.caseDetail, { id: onboardingId ?? "" }),
        WfWorkflowDetailSchema,
      ),
    retry: false,
  });
}

// The open tasks of an onboarding: the person's queue and the choices a simulated system waits for.
export function useOnboardingTasks(onboardingId: string | null) {
  const base = useConsoleKey();
  return useQuery({
    queryKey: [...base, "tasks", onboardingId ?? ""] as const,
    enabled: onboardingId !== null,
    queryFn: () =>
      send(
        withQuery(WF_CONSOLE_PATHS.tasks, { onboarding_id: onboardingId ?? "" }),
        WfTaskListSchema,
      ),
    retry: false,
  });
}

export function useHandoffMilestones(onboardingId: string | null) {
  const base = useConsoleKey();
  return useQuery({
    queryKey: [...base, "milestones", onboardingId ?? ""] as const,
    enabled: onboardingId !== null,
    queryFn: () =>
      send(
        buildPath(WF_CONSOLE_PATHS.milestones, { id: onboardingId ?? "" }),
        HandoffReadinessSchema,
      ),
    retry: false,
  });
}

export function useStartOptions() {
  const base = useConsoleKey();
  return useQuery({
    queryKey: [...base, "start-options"],
    queryFn: () => send(WF_CONSOLE_PATHS.startOptions, WfStartOptionsSchema),
    retry: false,
  });
}

/** Who already holds a Salesforce Account id (the start form's duplicate check). */
export function useSalesforceIdCheck(id: string) {
  const value = id.trim();
  const base = useConsoleKey();
  return useQuery({
    queryKey: [...base, "salesforce-id", value],
    enabled: value !== "",
    queryFn: () =>
      send(withQuery(WF_CONSOLE_PATHS.salesforceId, { id: value }), WfSalesforceIdCheckSchema),
    retry: false,
  });
}

/** Whether any customer already has this name (the start form's duplicate check). */
export function useCustomerNameCheck(name: string) {
  const value = name.trim();
  const base = useConsoleKey();
  return useQuery({
    queryKey: [...base, "customer-name", value],
    enabled: value !== "",
    queryFn: () =>
      send(withQuery(WF_CONSOLE_PATHS.customerName, { name: value }), WfCustomerNameCheckSchema),
    retry: false,
  });
}

/** The customer code an opportunity id gets (and the one typed instead, if any). */
export function useTenantCode(opportunityId: string, code?: string) {
  const opp = opportunityId.trim();
  const base = useConsoleKey();
  return useQuery({
    queryKey: [...base, "tenant-code", opp, code ?? ""],
    enabled: opp !== "",
    queryFn: () =>
      send(
        withQuery(WF_CONSOLE_PATHS.tenantCode, { opportunity_id: opp, code }),
        WfTenantCodePreviewSchema,
      ),
    retry: false,
  });
}

/** For picking a free Salesforce id: asks the worker whether a candidate is taken. A failed check
 *  is "not known to be free", never "free". */
export async function isSalesforceIdFree(id: string): Promise<boolean> {
  try {
    const found = await send(
      withQuery(WF_CONSOLE_PATHS.salesforceId, { id }),
      WfSalesforceIdCheckSchema,
    );
    return found.kind === "new";
  } catch (error) {
    // An ended session is not "the id is taken": let the caller see it. Any other failure counts
    // as "not free" (the person types an id).
    if (isUnauthorized(error)) throw error;
    return false;
  }
}

export function useInbox(onboardingId: string | null) {
  const base = useConsoleKey();
  return useQuery({
    queryKey: [...base, "inbox", onboardingId] as const,
    // the Inbox is never asked for every case: without a chosen onboarding it asks for nothing
    enabled: onboardingId !== null,
    queryFn: () =>
      send(
        withQuery(WF_CONSOLE_PATHS.inbox, { onboarding_id: onboardingId ?? undefined }),
        WfInboxListSchema,
      ),
    retry: false,
  });
}

export function useOutbox(onboardingId: string | null) {
  const base = useConsoleKey();
  return useQuery({
    queryKey: [...base, "outbox", onboardingId] as const,
    queryFn: () =>
      send(
        withQuery(WF_CONSOLE_PATHS.outbox, { onboarding_id: onboardingId ?? undefined }),
        WfOutboxListSchema,
      ),
    retry: false,
  });
}

/** The staff who hold a role, fetched once (the fast forward picks the first one as the case owner). */
export async function fetchStaffWithRole(
  role: string,
): Promise<{ user_id: string; display_name: string }[]> {
  return send(withQuery(WF_CONSOLE_PATHS.staff, { role }), WfStaffListSchema);
}

/** The staff who hold a role: the choices of a task that asks who owns the case. */
export function useStaffWithRole(role: string | null) {
  const base = useConsoleKey();
  return useQuery({
    queryKey: [...base, "staff", role ?? ""],
    enabled: role !== null,
    queryFn: () => send(withQuery(WF_CONSOLE_PATHS.staff, { role: role ?? "" }), WfStaffListSchema),
    retry: false,
  });
}

/** Sends any event to POST /events exactly as typed (the payload editor and the start form). */
export function useSendEvent() {
  const queryClient = useQueryClient();
  const base = useConsoleKey();
  return useMutation({
    mutationFn: (payload: unknown): Promise<WfEventAccepted> =>
      send(WF_CONSOLE_PATHS.events, WfEventAcceptedSchema, { method: "POST", body: payload }),
    onSuccess: () => refreshSoon(queryClient, base),
  });
}

export interface ApproveInput {
  taskId: string;
  answer?: string;
  identifiers?: Record<string, string>;
  values?: Record<string, unknown>;
  ownerUserUid?: string;
  note?: string;
}

export function useApproveTask() {
  const queryClient = useQueryClient();
  const base = useConsoleKey();
  return useMutation({
    mutationFn: (input: ApproveInput) =>
      send(buildPath(WF_CONSOLE_PATHS.taskApprove, { id: input.taskId }), WfApprovedSchema, {
        method: "POST",
        body: {
          actor: CONSOLE_ACTOR,
          ...(input.answer ? { answer: input.answer } : {}),
          identifiers: input.identifiers ?? {},
          values: input.values ?? {},
          ...(input.ownerUserUid ? { owner_user_uid: input.ownerUserUid } : {}),
          ...(input.note ? { note: input.note } : {}),
        },
      }),
    onSettled: () => refreshSoon(queryClient, base),
  });
}

export function useUploadDocument() {
  const queryClient = useQueryClient();
  const base = useConsoleKey();
  return useMutation({
    mutationFn: (input: { onboardingId: string; documentType: string; fileName: string }) =>
      send(WF_CONSOLE_PATHS.documentsUpload, WfUploadedSchema, {
        method: "POST",
        body: {
          onboarding_id: input.onboardingId,
          document_type: input.documentType,
          file_name: input.fileName,
          actor: CONSOLE_ACTOR,
        },
      }),
    onSuccess: () => refreshSoon(queryClient, base),
  });
}

export function useTrashCase(kind: "trash" | "restore") {
  const queryClient = useQueryClient();
  const base = useConsoleKey();
  const path = kind === "trash" ? WF_CONSOLE_PATHS.caseTrash : WF_CONSOLE_PATHS.caseRestore;
  return useMutation({
    mutationFn: (onboardingId: string) =>
      send(buildPath(path, { id: onboardingId }), WfOkSchema, { method: "POST" }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: base }),
  });
}

export function useMoveTime() {
  const queryClient = useQueryClient();
  const base = useConsoleKey();
  return useMutation({
    mutationFn: (input: { onboardingId: string; days: number }) =>
      send(buildPath(WF_CONSOLE_PATHS.caseMoveTime, { id: input.onboardingId }), WfOkSchema, {
        method: "POST",
        body: { days: input.days },
      }),
    onSuccess: () => refreshSoon(queryClient, base),
  });
}

export function useRetryAction() {
  const queryClient = useQueryClient();
  const base = useConsoleKey();
  return useMutation({
    mutationFn: (actionId: string) =>
      send(buildPath(WF_CONSOLE_PATHS.outboxRetry, { id: actionId }), WfOkSchema, {
        method: "POST",
      }),
    onSuccess: () => refreshSoon(queryClient, base),
  });
}

// ---- The Configurator Engine: the workflow definition (draft -> validate -> approve -> publish).
// The engine's /configurator routes need configurator.access: staff without it get a 403, which
// the tab shows as such (ConsoleError.status).

/** The key of the Configurator Engine's queries (under the person's console key). */
export function useCfgKey(): readonly [...ConsoleKey, "cfg"] {
  const base = useConsoleKey();
  return useMemo(() => [...base, "cfg"] as const, [base]);
}

/** 403: the signed-in person may use the console but not the configurator. */
export const isRefused = (error: unknown): boolean =>
  error instanceof ConsoleError && error.status === 403;

export function useCfgWorkflows() {
  const cfg = useCfgKey();
  return useQuery({
    queryKey: [...cfg, "workflows"],
    queryFn: () => send(WF_CONSOLE_PATHS.cfgWorkflows, CfgWorkflowListSchema),
    retry: false,
  });
}

export function useCfgVersion(versionId: string | null) {
  const cfg = useCfgKey();
  return useQuery({
    queryKey: [...cfg, "version", versionId ?? ""],
    enabled: versionId !== null && versionId !== "",
    queryFn: () =>
      send(buildPath(WF_CONSOLE_PATHS.cfgVersion, { id: versionId ?? "" }), CfgVersionSchema),
    retry: false,
  });
}

/** Creates the draft of a workflow from its newest version, or opens the one already there. */
export function useMakeDraft() {
  const queryClient = useQueryClient();
  const cfg = useCfgKey();
  return useMutation({
    mutationFn: (workflowKey: string) =>
      send(buildPath(WF_CONSOLE_PATHS.cfgDraft, { key: workflowKey }), CfgDraftSchema, {
        method: "POST",
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: cfg }),
  });
}

export function useValidateVersion() {
  return useMutation({
    mutationFn: (versionId: string) =>
      send(buildPath(WF_CONSOLE_PATHS.cfgValidate, { id: versionId }), CfgValidationSchema, {
        method: "POST",
      }),
  });
}

export function useMoveVersion(kind: "approve" | "publish") {
  const queryClient = useQueryClient();
  const cfg = useCfgKey();
  const path = kind === "approve" ? WF_CONSOLE_PATHS.cfgApprove : WF_CONSOLE_PATHS.cfgPublish;
  return useMutation({
    mutationFn: (versionId: string) =>
      send(buildPath(path, { id: versionId }), CfgMovedSchema, { method: "POST" }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: cfg }),
  });
}

export type CfgEdit = "step" | "dependency" | "action" | "fact" | "milestone";
const CFG_EDIT_PATHS: Record<CfgEdit, string> = {
  step: WF_CONSOLE_PATHS.cfgStep,
  dependency: WF_CONSOLE_PATHS.cfgDependency,
  action: WF_CONSOLE_PATHS.cfgAction,
  fact: WF_CONSOLE_PATHS.cfgFact,
  milestone: WF_CONSOLE_PATHS.cfgMilestone,
};

/** Saves the changed fields of one row of a draft (the engine refuses a version that is not one). */
export function useCfgPatch(kind: CfgEdit) {
  const queryClient = useQueryClient();
  const cfg = useCfgKey();
  return useMutation({
    mutationFn: (input: { id: string; body: Record<string, unknown> }) =>
      send(buildPath(CFG_EDIT_PATHS[kind], { id: input.id }), CfgChangedSchema, {
        method: "PATCH",
        body: input.body,
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: cfg }),
  });
}

export function useAddMilestone() {
  const queryClient = useQueryClient();
  const cfg = useCfgKey();
  return useMutation({
    mutationFn: (input: { versionId: string; body: Record<string, unknown> }) =>
      send(
        buildPath(WF_CONSOLE_PATHS.cfgVersionMilestones, { id: input.versionId }),
        CfgChangedSchema,
        { method: "POST", body: input.body },
      ),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: cfg }),
  });
}

export function useDeleteMilestone() {
  const queryClient = useQueryClient();
  const cfg = useCfgKey();
  return useMutation({
    mutationFn: (milestoneId: string) =>
      send(buildPath(WF_CONSOLE_PATHS.cfgMilestone, { id: milestoneId }), CfgChangedSchema, {
        method: "DELETE",
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: cfg }),
  });
}
