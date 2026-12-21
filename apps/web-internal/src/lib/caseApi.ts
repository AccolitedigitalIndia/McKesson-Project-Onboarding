import {
  API_PATHS,
  buildPath,
  CaseDetailResponseSchema,
  CaseReleaseReviewSchema,
  CaseTaskSchema,
  CaseTasksResponseSchema,
  type AnswerTaskRequest,
  type CaseDetailResponse,
  type CaseReleaseReview,
  type CaseTask,
  type CaseTasksResponse,
  type ChangeReleaseConfigRequest,
  type SettleReleaseIssueRequest,
  type StaffRole,
} from "@mckesson/api-types";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getJson, postJson, queueKeys, QueueApiError, withRole } from "./queueApi";

// Command Center Case Details (bff-internal app/routes/cases.py). Components never call fetch:
// they use these hooks.

export const caseKeys = {
  all: ["staff", "case"] as const,
  detail: (caseId: string, role: StaffRole | null) => ["staff", "case", caseId, role] as const,
  tasks: (caseId: string, role: StaffRole) => ["staff", "case", caseId, role, "tasks"] as const,
};

// A missing case or a refused role will not change on a retry.
const retry = (count: number, error: QueueApiError) =>
  (error.status === 0 || error.status >= 500) && count < 2;

/** One case, as `role` sees it. With no role, the server opens it in the first of the caller's
 * roles that may see the case, and says which in the response. */
export function useCaseDetail(caseId: string, role: StaffRole | null) {
  const client = useQueryClient();
  return useQuery<CaseDetailResponse, QueueApiError>({
    queryKey: caseKeys.detail(caseId, role),
    queryFn: async ({ signal }) => {
      const path = buildPath(API_PATHS.staffCase, { caseId });
      const detail = await getJson(role ? withRole(path, role) : path, (v) =>
        CaseDetailResponseSchema.parse(v),
      );
      // Opened with no role named: the page then names the role the server chose in the address.
      // Keep this answer under that role too, so the page does not go back to loading.
      // Not once the query was cancelled (the cache is cleared on sign-out and on a 401): an
      // answer that arrives late must not put the last person's case back in the cache.
      if (!role && !signal.aborted)
        client.setQueryData(caseKeys.detail(caseId, detail.role), detail);
      return detail;
    },
    retry,
  });
}

/** The case's tasks the role sees, open and done. */
export function useCaseTasks(caseId: string, role: StaffRole) {
  return useQuery<CaseTasksResponse, QueueApiError>({
    queryKey: caseKeys.tasks(caseId, role),
    queryFn: () =>
      getJson(withRole(buildPath(API_PATHS.staffCaseTasks, { caseId }), role), (v) =>
        CaseTasksResponseSchema.parse(v),
      ),
    retry,
  });
}

export interface TaskAnswerInput {
  taskId: string;
  body: AnswerTaskRequest;
}

/** Answer a task. An answer can move the whole case (a release, a new owner, a cancellation),
 * so the case, its tasks and every queue are read again after. */
export function useAnswerTask(caseId: string, role: StaffRole) {
  const client = useQueryClient();
  return useMutation<CaseTask, QueueApiError, TaskAnswerInput>({
    mutationFn: (input) => {
      const path = buildPath(API_PATHS.staffCaseTaskAnswer, { caseId, taskId: input.taskId });
      return postJson(withRole(path, role), input.body, (v) => CaseTaskSchema.parse(v));
    },
    onSettled: () => {
      void client.invalidateQueries({ queryKey: [...caseKeys.all, caseId] });
      void client.invalidateQueries({ queryKey: queueKeys.all });
      void client.invalidateQueries({ queryKey: queueKeys.allNotifications });
    },
  });
}

export type ReleaseReviewInput =
  | { kind: "issue"; issueId: string; body: SettleReleaseIssueRequest }
  | { kind: "config"; key: string; body: ChangeReleaseConfigRequest };

/** Sales, before the release: settle a difference or change a preset setting. The case is read
 * again after (its review, its history) and so are the queues (the count of differences). */
export function useReleaseReviewAction(caseId: string) {
  const client = useQueryClient();
  return useMutation<CaseReleaseReview, QueueApiError, ReleaseReviewInput>({
    mutationFn: (input) => {
      const path =
        input.kind === "issue"
          ? buildPath(API_PATHS.staffCaseReleaseIssue, { caseId, issueId: input.issueId })
          : buildPath(API_PATHS.staffCaseReleaseConfig, { caseId, key: input.key });
      return postJson(path, input.body, (v) => CaseReleaseReviewSchema.parse(v));
    },
    onSettled: () => {
      void client.invalidateQueries({ queryKey: [...caseKeys.all, caseId] });
      void client.invalidateQueries({ queryKey: queueKeys.all });
    },
  });
}

/** Sales "Start onboarding" from the case page: the dashboard's release, then the case again. */
export function useReleaseCase(caseId: string) {
  const client = useQueryClient();
  return useMutation<unknown, QueueApiError, void>({
    mutationFn: () =>
      postJson(buildPath(API_PATHS.staffCaseRelease, { caseId }), undefined, (v) => v),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: [...caseKeys.all, caseId] });
      void client.invalidateQueries({ queryKey: queueKeys.all });
      void client.invalidateQueries({ queryKey: queueKeys.allNotifications });
    },
  });
}
