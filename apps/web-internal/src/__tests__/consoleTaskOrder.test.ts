import type { WfTask } from "@mckesson/api-types";
import { describe, expect, it } from "vitest";
import { inStepOrder, stepRank } from "../lib/consoleTaskOrder";

const task = (id: string, step: string | null) => ({ task_id: id, step }) as WfTask;

describe("the queue order", () => {
  it("ranks a step code by its number", () => {
    expect(stepRank("S03")).toBe(3);
    expect(stepRank("S41")).toBe(41);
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
