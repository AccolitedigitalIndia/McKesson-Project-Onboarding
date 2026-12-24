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
} from "@mckesson/api-types";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getJson, postJson, queueKeys, QueueApiError } from "./queueApi";

// Command Center Case Details (bff-internal app/routes/cases.py). Components never call fetch:
// they use these hooks.

export const caseKeys = {
  all: ["staff", "case"] as const,
  detail: (caseId: string) => ["staff", "case", caseId] as const,
  tasks: (caseId: string) => ["staff", "case", caseId, "tasks"] as const,
};

// A missing case or a refused role will not change on a retry.
const retry = (count: number, error: QueueApiError) =>
  (error.status === 0 || error.status >= 500) && count < 2;

/** One case. No role is sent: the server opens it in the first of the caller's roles that may
 * see the case, and says which in the response. */
export function useCaseDetail(caseId: string) {
  return useQuery<CaseDetailResponse, QueueApiError>({
    queryKey: caseKeys.detail(caseId),
    queryFn: () =>
      getJson(buildPath(API_PATHS.staffCase, { caseId }), (v) => CaseDetailResponseSchema.parse(v)),
    retry,
  });
}

/** The case's tasks the person sees (all their roles together), open and done. */
export function useCaseTasks(caseId: string) {
  return useQuery<CaseTasksResponse, QueueApiError>({
    queryKey: caseKeys.tasks(caseId),
    queryFn: () =>
      getJson(buildPath(API_PATHS.staffCaseTasks, { caseId }), (v) =>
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
export function useAnswerTask(caseId: string) {
  const client = useQueryClient();
  return useMutation<CaseTask, QueueApiError, TaskAnswerInput>({
    mutationFn: (input) => {
      const path = buildPath(API_PATHS.staffCaseTaskAnswer, { caseId, taskId: input.taskId });
      return postJson(path, input.body, (v) => CaseTaskSchema.parse(v));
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
