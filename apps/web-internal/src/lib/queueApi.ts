import {
  API_PATHS,
  buildPath,
  CaseActionResultSchema,
  ErrorEnvelopeSchema,
  RoleQueueResponseSchema,
  StaffNotificationsResponseSchema,
  type CaseActionResult,
  type RoleQueueResponse,
  type StaffNotificationsResponse,
  type StaffRole,
} from "@onboard/api-types";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useUserActive } from "../hooks/useUserActive";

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
    // The standard error body (ADR-0005): `detail`, and the shared envelope with the support
    // reference. Each is read only if it has the expected shape.
    const body: unknown = await res.json();
    const envelope = ErrorEnvelopeSchema.safeParse(body);
    if (envelope.success) reference = envelope.data.error.reference ?? null;
    const d = body && typeof body === "object" ? (body as { detail?: unknown }).detail : null;
    if (typeof d === "string") detail = d;
  } catch {
    // Not JSON (a proxy error page): the status is all there is.
  }
  return new QueueApiError(res.status, detail, reference);
}

/** Status of a response this app could not read: the server answered, but not in the shape
 * the shared schemas expect (the API and the app are out of step). Not retried. */
export const UNREADABLE_RESPONSE = -1;

/** Every failure becomes a QueueApiError: status 0 for the network, UNREADABLE_RESPONSE for a
 * body that does not match the contract (so drift is not mistaken for a network fault). */
async function guarded<T>(run: () => Promise<T>): Promise<T> {
  try {
    return await run();
  } catch (err) {
    if (err instanceof QueueApiError) throw err;
    if (err instanceof Error && err.name === "ZodError")
      throw new QueueApiError(UNREADABLE_RESPONSE, "unreadable", null);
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

const POLL_MS = 60_000;

/** Polls `keys` every minute, but only while the person is using the page (see useUserActive),
 * and catches up once when they come back. Returns the interval for `refetchInterval`. */
function usePolling(keys: readonly unknown[], enabled: boolean): number | false {
  const client = useQueryClient();
  const active = useUserActive(POLL_MS);
  const wasActive = useRef(true);
  const key = JSON.stringify(keys);
  useEffect(() => {
    if (active && !wasActive.current && enabled)
      void client.invalidateQueries({ queryKey: JSON.parse(key) as unknown[] });
    wasActive.current = active;
  }, [active, enabled, client, key]);
  return active ? POLL_MS : false;
}

/** The caller's queue for one of their roles. Refreshes every minute while the page is in use. */
export function useRoleQueue(role: StaffRole | null) {
  const queryKey = role ? queueKeys.queue(role) : ["staff", "queue", "none"];
  const refetchInterval = usePolling(queryKey, role !== null);
  return useQuery<RoleQueueResponse, QueueApiError>({
    queryKey,
    queryFn: () =>
      getJson(withRole(API_PATHS.staffQueue, needRole(role)), (v) =>
        RoleQueueResponseSchema.parse(v),
      ),
    enabled: role !== null,
    refetchInterval,
    retry: (count, error) => (error.status === 0 || error.status >= 500) && count < 2,
  });
}

export function useNotifications(role: StaffRole | null) {
  const queryKey = role ? queueKeys.notifications(role) : ["staff", "notifications", "none"];
  const refetchInterval = usePolling(queryKey, role !== null);
  return useQuery<StaffNotificationsResponse, QueueApiError>({
    queryKey,
    queryFn: () =>
      getJson(withRole(API_PATHS.staffNotifications, needRole(role)), (v) =>
        StaffNotificationsResponseSchema.parse(v),
      ),
    enabled: role !== null,
    refetchInterval,
    retry: false,
  });
}

/** The most ids one "mark read" call may carry (the API refuses more). */
export const MARK_READ_MAX = 100;

export function useMarkNotificationsRead(role: StaffRole | null) {
  const client = useQueryClient();
  return useMutation<unknown, QueueApiError, string[]>({
    // Every id is sent, in calls of at most MARK_READ_MAX: "mark all read" never leaves the
    // rest unread without saying so.
    mutationFn: async (ids) => {
      for (let i = 0; i < ids.length; i += MARK_READ_MAX)
        await postJson(
          API_PATHS.staffNotificationsRead,
          { ids: ids.slice(i, i + MARK_READ_MAX) },
          (v) => v,
        );
    },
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
