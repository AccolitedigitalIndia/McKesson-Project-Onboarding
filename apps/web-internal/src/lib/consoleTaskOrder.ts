import type { WfTask } from "@mckesson/api-types";

/** The number of a step code ("S03" is 3, "S41" is 41); a task with no step goes last. */
export function stepRank(step: string | null | undefined): number {
  const match = /(\d+)/.exec(step ?? "");
  return match ? Number(match[1]) : Number.POSITIVE_INFINITY;
}

/** The queue in step order, and inside a step first come, first served: the API sends the tasks in the order
 *  they were made, and this sort keeps that order for tasks of the same step. */
export function inStepOrder(tasks: readonly WfTask[]): WfTask[] {
  return tasks
    .map((task, index) => ({ task, index }))
    .sort((a, b) => stepRank(a.task.step) - stepRank(b.task.step) || a.index - b.index)
    .map(({ task }) => task);
}
