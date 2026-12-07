import {
  API_PATHS,
  buildPath,
  CaseActionResultSchema,
  RoleQueueResponseSchema,
  StaffNotificationsResponseSchema,
  type CaseActionResult,
  type RoleQueueResponse,
  type StaffNotificationsResponse,
  type StaffRole,
} from "@onboard/api-types";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

// Command Center queue, dashboard actions and notifications (bff-internal app/routes/queue.py).
// Components never call fetch: they use these hooks.

export class QueueApiError extends Error {
  constructor(
    readonly status: number,
    /** The API's `detail` (e.g. "not_allowed_now"), when it sent one. */
    readonly detail: string | null,
    /** The support reference from the error envelope (ADR-0005), when there is one. */
    readonly reference: string | null,
  ) {
    super(`HTTP ${status}${detail ? `: ${detail}` : ""}`);
  }
}

async function failure(res: Response): Promise<QueueApiError> {
  let detail: string | null = null;
  let reference: string | null = null;
  try {
    const body: unknown = await res.json();
    if (body && typeof body === "object") {
      const b = body as { detail?: unknown; error?: { reference?: unknown } };
      if (typeof b.detail === "string") detail = b.detail;
      if (typeof b.error?.reference === "string") reference = b.error.reference;
    }
  } catch {
    // Not JSON (a proxy error page): the status is all there is.
  }
  return new QueueApiError(res.status, detail, reference);
}

/** Every failure becomes a QueueApiError: status 0 for the network or an unexpected body. */
async function guarded<T>(run: () => Promise<T>): Promise<T> {
  try {
    return await run();
  } catch (err) {
    if (err instanceof QueueApiError) throw err;
    throw new QueueApiError(0, null, null);
  }
}

function getJson<T>(url: string, parse: (v: unknown) => T): Promise<T> {
  return guarded(async () => {
    const res = await fetch(url, { credentials: "include" });
    if (!res.ok) throw await failure(res);
    return parse(await res.json());
  });
}

function postJson<T>(url: string, body: unknown, parse: (v: unknown) => T): Promise<T> {
  return guarded(async () => {
    const res = await fetch(url, {
      method: "POST",
      credentials: "include",
      headers: { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!res.ok) throw await failure(res);
    return parse(res.status === 204 ? {} : await res.json());
  });
}

function needRole(role: StaffRole | null): StaffRole {
  if (!role) throw new QueueApiError(0, "no_role", null);
  return role;
}

const withRole = (path: string, role: StaffRole) => `${path}?${new URLSearchParams({ role })}`;

export const queueKeys = {
  all: ["staff", "queue"] as const,
  queue: (role: StaffRole) => ["staff", "queue", role] as const,
  allNotifications: ["staff", "notifications"] as const,
  notifications: (role: StaffRole) => ["staff", "notifications", role] as const,
};

/** The caller's queue for one of their roles. Refreshes every minute while open. */
export function useRoleQueue(role: StaffRole | null) {
  return useQuery<RoleQueueResponse, QueueApiError>({
    queryKey: role ? queueKeys.queue(role) : ["staff", "queue", "none"],
    queryFn: () =>
      getJson(withRole(API_PATHS.staffQueue, needRole(role)), (v) =>
        RoleQueueResponseSchema.parse(v),
      ),
    enabled: role !== null,
    refetchInterval: 60_000,
    retry: (count, error) => (error.status === 0 || error.status >= 500) && count < 2,
  });
}

export function useNotifications(role: StaffRole | null) {
  return useQuery<StaffNotificationsResponse, QueueApiError>({
    queryKey: role ? queueKeys.notifications(role) : ["staff", "notifications", "none"],
    queryFn: () =>
      getJson(withRole(API_PATHS.staffNotifications, needRole(role)), (v) =>
        StaffNotificationsResponseSchema.parse(v),
      ),
    enabled: role !== null,
    refetchInterval: 60_000,
    retry: false,
  });
}

export function useMarkNotificationsRead(role: StaffRole | null) {
  const client = useQueryClient();
  return useMutation<unknown, QueueApiError, string[]>({
    mutationFn: (ids) => postJson(API_PATHS.staffNotificationsRead, { ids }, (v) => v),
    onSettled: () => {
      if (role) void client.invalidateQueries({ queryKey: queueKeys.notifications(role) });
    },
  });
}

export type CaseActionInput =
  | { kind: "assign"; caseId: string; ownerId: string }
  | { kind: "release"; caseId: string }
  | { kind: "pickup"; caseId: string };

function actionRequest(input: CaseActionInput): Promise<CaseActionResult> {
  const parse = (v: unknown) => CaseActionResultSchema.parse(v);
  const params = { caseId: input.caseId };
  switch (input.kind) {
    case "assign":
      return postJson(
        buildPath(API_PATHS.staffCaseAssign, params),
        { ownerId: input.ownerId },
        parse,
      );
    case "release":
      return postJson(buildPath(API_PATHS.staffCaseRelease, params), undefined, parse);
    case "pickup":
      return postJson(buildPath(API_PATHS.staffCasePickup, params), undefined, parse);
  }
}

/** Assign, release or pick up a case; every queue and notification list is re-read after. */
export function useCaseAction() {
  const client = useQueryClient();
  return useMutation<CaseActionResult, QueueApiError, CaseActionInput>({
    mutationFn: actionRequest,
    onSettled: () => {
      void client.invalidateQueries({ queryKey: queueKeys.all });
      void client.invalidateQueries({ queryKey: queueKeys.allNotifications });
    },
  });
}
