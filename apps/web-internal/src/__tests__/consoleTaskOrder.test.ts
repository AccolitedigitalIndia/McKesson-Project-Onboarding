import type { WfTask } from "@mckesson/api-types";
import { describe, expect, it } from "vitest";
import { groupByRole, inStepOrder, stepRank } from "../lib/consoleTaskOrder";

const task = (id: string, step: string | null) => ({ task_id: id, step }) as WfTask;

describe("the queue order", () => {
  it("ranks a step code by its number", () => {
    expect(stepRank("S03")).toBe(303);
    expect(stepRank("S41")).toBe(441);
    // the page's step comes first: Step 3 intake (S31) before Step 4 (S41), Step 4 (S48) before Step 5 (S05)
    expect(stepRank("S31")).toBeLessThan(stepRank("S41"));
    expect(stepRank("S48")).toBeLessThan(stepRank("S05"));
    expect(stepRank("S03")).toBeLessThan(stepRank("S31"));
    expect(stepRank(null)).toBe(Number.POSITIVE_INFINITY);
  });

  it("lists by step, and keeps the order the tasks came in inside a step", () => {
    const sorted = inStepOrder([
      task("a", "S41"),
      task("b", "S31"),
      task("c", null),
      task("d", "S31"),
      task("e", "S02"),
    ]);
    expect(sorted.map((t) => t.task_id)).toEqual(["e", "b", "d", "a", "c"]);
  });
});

describe("groupByRole", () => {
  it("makes one box per role, in the order the roles first appear, keeping each role's order", () => {
    const t = (id: string, role: string) => ({ task_id: id, role }) as never;
    const groups = groupByRole([
      t("a", "sales"),
      t("b", "primary"),
      t("c", "sales"),
      t("d", "primary"),
    ]);
    expect(groups.map((g) => g.role)).toEqual(["sales", "primary"]);
    expect(groups[0]!.tasks.map((x) => x.task_id)).toEqual(["a", "c"]);
    expect(groups[1]!.tasks.map((x) => x.task_id)).toEqual(["b", "d"]);
  });
});
