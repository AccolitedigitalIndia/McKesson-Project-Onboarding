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

/** A refused or failed call: the HTTP status and the message the worker (or the proxy) gave. */
export class ConsoleError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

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

async function messageOf(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === "object") {
      const { error, detail } = body as { error?: { message?: unknown }; detail?: unknown };
      if (typeof error?.message === "string") return error.message;
      if (typeof detail === "string") return detail;
    }
  } catch {
    // No JSON body: the status text says what happened.
  }
  return response.statusText || `HTTP ${response.status}`;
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
  if (!response.ok) throw new ConsoleError(response.status, await messageOf(response));
  return schema.parse(await response.json());
}

const withQuery = (url: string, params: Record<string, string | undefined>): string => {
  const query = Object.entries(params)
    .filter((entry): entry is [string, string] => entry[1] !== undefined && entry[1] !== "")
    .map(([key, value]) => `${key}=${encodeURIComponent(value)}`)
    .join("&");
  return query ? `${url}?${query}` : url;
};

// The cache is per person: ConsolePage removes every query under CONSOLE_KEY when the signed-in
// person changes, on a 401 and when the page closes, so one person never sees another's data.
export const CONSOLE_KEY = ["wf-console"] as const;
export const CONSOLE_KEYS = {
  workflows: (trashed: boolean) => [...CONSOLE_KEY, "workflows", trashed] as const,
  detail: (id: string) => [...CONSOLE_KEY, "detail", id] as const,
  tasks: (id: string) => [...CONSOLE_KEY, "tasks", id] as const,
  milestones: (id: string) => [...CONSOLE_KEY, "milestones", id] as const,
  inbox: (id: string | null) => [...CONSOLE_KEY, "inbox", id] as const,
  outbox: (id: string | null) => [...CONSOLE_KEY, "outbox", id] as const,
};

// The controller takes a moment to answer an event: refresh now and once more a little later,
// the way the old page reloaded a second or so after each action.
export const REFRESH_AGAIN_MS = 1500;
let refreshTimer: ReturnType<typeof setTimeout> | undefined;
// False while the console page is closed: a send that finishes after the page closed must not
// arm a second refresh that outlives it. The page sets it on mount and on close.
let consoleOpen = true;

export function setConsoleOpen(open: boolean): void {
  consoleOpen = open;
}

// The sign-in path of the page (set by useConsoleSession). Calls that are not queries or
// mutations (the Salesforce id check) report a 401 through it, so they redirect like the rest.
let onUnauthorized: ((error: unknown) => void) | undefined;

export function setUnauthorizedHandler(handler: ((error: unknown) => void) | undefined): void {
  onUnauthorized = handler;
}

/** Sends the person to sign in when `error` is a 401; returns whether it was one. */
export function reportUnauthorized(error: unknown): boolean {
  if (!isUnauthorized(error)) return false;
  onUnauthorized?.(error);
  return true;
}

/** Stops the pending second refresh (the console page calls it when it closes). */
export function cancelRefreshSoon(): void {
  if (refreshTimer !== undefined) clearTimeout(refreshTimer);
  refreshTimer = undefined;
}

export function refreshSoon(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: CONSOLE_KEY });
  cancelRefreshSoon();
  if (!consoleOpen) return;
  refreshTimer = setTimeout(() => {
    refreshTimer = undefined;
    void queryClient.invalidateQueries({ queryKey: CONSOLE_KEY });
  }, REFRESH_AGAIN_MS);
}

export function useWorkflows(trashed: boolean) {
  return useQuery({
    queryKey: CONSOLE_KEYS.workflows(trashed),
    queryFn: () =>
      send(
        withQuery(WF_CONSOLE_PATHS.cases, { trashed: trashed ? "true" : undefined }),
        WfWorkflowListSchema,
      ),
    retry: false,
  });
}

export function useWorkflowDetail(onboardingId: string | null) {
  return useQuery({
    queryKey: CONSOLE_KEYS.detail(onboardingId ?? ""),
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
  return useQuery({
    queryKey: CONSOLE_KEYS.tasks(onboardingId ?? ""),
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
  return useQuery({
    queryKey: CONSOLE_KEYS.milestones(onboardingId ?? ""),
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
  return useQuery({
    queryKey: [...CONSOLE_KEY, "start-options"],
    queryFn: () => send(WF_CONSOLE_PATHS.startOptions, WfStartOptionsSchema),
    retry: false,
  });
}

/** Who already holds a Salesforce Account id (the start form's duplicate check). */
export function useSalesforceIdCheck(id: string) {
  const value = id.trim();
  return useQuery({
    queryKey: [...CONSOLE_KEY, "salesforce-id", value],
    enabled: value !== "",
    queryFn: () =>
      send(withQuery(WF_CONSOLE_PATHS.salesforceId, { id: value }), WfSalesforceIdCheckSchema),
    retry: false,
  });
}

/** The customer code an opportunity id gets (and the one typed instead, if any). */
export function useTenantCode(opportunityId: string, code?: string) {
  const opp = opportunityId.trim();
  return useQuery({
    queryKey: [...CONSOLE_KEY, "tenant-code", opp, code ?? ""],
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
  return useQuery({
    queryKey: CONSOLE_KEYS.inbox(onboardingId),
    queryFn: () =>
      send(
        withQuery(WF_CONSOLE_PATHS.inbox, { onboarding_id: onboardingId ?? undefined }),
        WfInboxListSchema,
      ),
    retry: false,
  });
}

export function useOutbox(onboardingId: string | null) {
  return useQuery({
    queryKey: CONSOLE_KEYS.outbox(onboardingId),
    queryFn: () =>
      send(
        withQuery(WF_CONSOLE_PATHS.outbox, { onboarding_id: onboardingId ?? undefined }),
        WfOutboxListSchema,
      ),
    retry: false,
  });
}

/** The staff who hold a role: the choices of a task that asks who owns the case. */
export function useStaffWithRole(role: string | null) {
  return useQuery({
    queryKey: [...CONSOLE_KEY, "staff", role ?? ""],
    enabled: role !== null,
    queryFn: () => send(withQuery(WF_CONSOLE_PATHS.staff, { role: role ?? "" }), WfStaffListSchema),
    retry: false,
  });
}

/** Sends any event to POST /events exactly as typed (the payload editor and the start form). */
export function useSendEvent() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: unknown): Promise<WfEventAccepted> =>
      send(WF_CONSOLE_PATHS.events, WfEventAcceptedSchema, { method: "POST", body: payload }),
    onSuccess: () => refreshSoon(queryClient),
  });
}

export interface ApproveInput {
  taskId: string;
  answer?: string;
  identifiers?: Record<string, string>;
  values?: Record<string, string>;
  ownerUserUid?: string;
  note?: string;
}

export function useApproveTask() {
  const queryClient = useQueryClient();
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
    onSettled: () => refreshSoon(queryClient),
  });
}

export function useUploadDocument() {
  const queryClient = useQueryClient();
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
    onSuccess: () => refreshSoon(queryClient),
  });
}

export function useTrashCase(kind: "trash" | "restore") {
  const queryClient = useQueryClient();
  const path = kind === "trash" ? WF_CONSOLE_PATHS.caseTrash : WF_CONSOLE_PATHS.caseRestore;
  return useMutation({
    mutationFn: (onboardingId: string) =>
      send(buildPath(path, { id: onboardingId }), WfOkSchema, { method: "POST" }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: CONSOLE_KEY }),
  });
}

export function useMoveTime() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { onboardingId: string; days: number }) =>
      send(buildPath(WF_CONSOLE_PATHS.caseMoveTime, { id: input.onboardingId }), WfOkSchema, {
        method: "POST",
        body: { days: input.days },
      }),
    onSuccess: () => refreshSoon(queryClient),
  });
}

export function useRetryAction() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (actionId: string) =>
      send(buildPath(WF_CONSOLE_PATHS.outboxRetry, { id: actionId }), WfOkSchema, {
        method: "POST",
      }),
    onSuccess: () => refreshSoon(queryClient),
  });
}

// ---- The Configurator Engine: the workflow definition (draft -> validate -> approve -> publish).
// The engine's /configurator routes need configurator.access: staff without it get a 403, which
// the tab shows as such (ConsoleError.status).

export const CFG_KEY = [...CONSOLE_KEY, "cfg"] as const;

/** 403: the signed-in person may use the console but not the configurator. */
export const isRefused = (error: unknown): boolean =>
  error instanceof ConsoleError && error.status === 403;

export function useCfgWorkflows() {
  return useQuery({
    queryKey: [...CFG_KEY, "workflows"],
    queryFn: () => send(WF_CONSOLE_PATHS.cfgWorkflows, CfgWorkflowListSchema),
    retry: false,
  });
}

export function useCfgVersion(versionId: string | null) {
  return useQuery({
    queryKey: [...CFG_KEY, "version", versionId ?? ""],
    enabled: versionId !== null && versionId !== "",
    queryFn: () =>
      send(buildPath(WF_CONSOLE_PATHS.cfgVersion, { id: versionId ?? "" }), CfgVersionSchema),
    retry: false,
  });
}

/** Creates the draft of a workflow from its newest version, or opens the one already there. */
export function useMakeDraft() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (workflowKey: string) =>
      send(buildPath(WF_CONSOLE_PATHS.cfgDraft, { key: workflowKey }), CfgDraftSchema, {
        method: "POST",
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: CFG_KEY }),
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
  const path = kind === "approve" ? WF_CONSOLE_PATHS.cfgApprove : WF_CONSOLE_PATHS.cfgPublish;
  return useMutation({
    mutationFn: (versionId: string) =>
      send(buildPath(path, { id: versionId }), CfgMovedSchema, { method: "POST" }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: CFG_KEY }),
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
  return useMutation({
    mutationFn: (input: { id: string; body: Record<string, unknown> }) =>
      send(buildPath(CFG_EDIT_PATHS[kind], { id: input.id }), CfgChangedSchema, {
        method: "PATCH",
        body: input.body,
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: CFG_KEY }),
  });
}

export function useAddMilestone() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { versionId: string; body: Record<string, unknown> }) =>
      send(
        buildPath(WF_CONSOLE_PATHS.cfgVersionMilestones, { id: input.versionId }),
        CfgChangedSchema,
        { method: "POST", body: input.body },
      ),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: CFG_KEY }),
  });
}

export function useDeleteMilestone() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (milestoneId: string) =>
      send(buildPath(WF_CONSOLE_PATHS.cfgMilestone, { id: milestoneId }), CfgChangedSchema, {
        method: "DELETE",
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: CFG_KEY }),
  });
}
