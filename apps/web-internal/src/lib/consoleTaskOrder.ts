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

export interface RoleGroup {
  role: string | null;
  tasks: WfTask[];
}

/** The playback page's queue panel: the open tasks grouped in a box per role (a role keeps its place at the
 *  first of its tasks, so the step order of the list is kept), the tasks of a role in their given order. */
export function groupByRole(tasks: readonly WfTask[]): RoleGroup[] {
  const groups: RoleGroup[] = [];
  for (const task of tasks) {
    const role = task.role ?? null;
    const group = groups.find((g) => g.role === role);
    if (group) group.tasks.push(task);
    else groups.push({ role, tasks: [task] });
  }
  return groups;
}
