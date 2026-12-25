import { describe, expect, it } from "vitest";
import { stepWithSubSteps, tabStepSelected } from "../lib/consoleStepGroups";

const CODES = ["S01", "S02", "S03", "S31", "S32", "S41", "S42", "S05"];

describe("stepWithSubSteps", () => {
  it("adds the intake sub-steps to Step 3", () => {
    expect(stepWithSubSteps("S03", CODES)).toEqual(["S03", "S31", "S32"]);
  });
  it("leaves a step with no sub-steps, and a sub-step, alone", () => {
    expect(stepWithSubSteps("S02", CODES)).toEqual(["S02"]);
    expect(stepWithSubSteps("S41", CODES)).toEqual(["S41"]);
    expect(stepWithSubSteps("S31", CODES)).toEqual(["S31"]);
  });
});

describe("tabStepSelected", () => {
  it("shows everything with no selection and only the selected step's number otherwise", () => {
    expect(tabStepSelected(new Set(), 2)).toBe(true);
    expect(tabStepSelected(new Set(["S03", "S31"]), 3)).toBe(true);
    expect(tabStepSelected(new Set(["S03", "S31"]), 2)).toBe(false);
    expect(tabStepSelected(new Set(["S41"]), 4)).toBe(true);
  });
});
