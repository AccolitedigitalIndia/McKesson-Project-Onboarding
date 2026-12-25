import type { WfAnswerOption, WfExpectedEvent, WfStepInstance, WfTask } from "@mckesson/api-types";
import { describe, expect, it } from "vitest";
import {
  FAST_FORWARD_NOTE,
  eventsToFire,
  expectedAnswer,
  isMine,
  openTargets,
  parseTarget,
  planTask,
  stepNumber,
  targetReached,
  uploadOf,
  verdictAfter,
} from "../lib/consoleFastForward";

const step = (code: string, name: string, started = true): WfStepInstance => ({
  code,
  name,
  status: "started",
  run_no: 1,
  waiting_on: [],
  started_at: started ? "2026-12-25T10:00:00Z" : null,
  done_at: null,
  mocks: [],
});
const answer = (
  status: string,
  label: string,
  extra: Partial<WfAnswerOption> = {},
): WfAnswerOption => ({
  status,
  label,
  ask_identifiers: [],
  requires_note: false,
  ask_values: [],
  ask_owner: false,
  owner_role: null,
  ask_data: null,
  ...extra,
});
const task = (extra: Partial<WfTask>): WfTask => ({
  task_id: "t1",
  onboarding_id: "o1",
  opportunity_id: "op",
  step: "S01",
  role: "bd.sales_ae",
  user_type: "internal",
  simulated: false,
  title: "A task",
  context: {},
  open_question: null,
  status: "open",
  completion_event_type: null,
  asks_identifiers: [],
  asks_values: [],
  answer_options: [],
  note: null,
  ...extra,
});
const offer = (event_type: string, for_steps: string[]): WfExpectedEvent => ({
  event_type,
  status: null,
  description: null,
  sends_values: false,
  sends_identifiers: false,
  for_steps,
  for_needs: [],
  values_template: {},
  identifiers_template: {},
});
const steps = [step("S02", "Step 2: Invitation"), step("S41", "Step 4: Credit review", false)];

describe("fast forward: the steps", () => {
  it("reads the step number from the started step's name, else from the code", () => {
    expect(stepNumber("S02", steps)).toBe(2);
    expect(stepNumber("S31", [])).toBe(3);
    expect(stepNumber("S05", [])).toBe(5);
    expect(stepNumber(null, [])).toBeNull();
  });
  it("has reached the target when a step of that number has started", () => {
    expect(targetReached(2, steps)).toBe(true);
    expect(targetReached(4, steps)).toBe(false);
    expect(targetReached("end", steps)).toBe(false);
    expect(parseTarget("end")).toBe("end");
    expect(parseTarget("5")).toBe(5);
  });
  it("touches only the earlier steps once the target has started", () => {
    expect(isMine(4, false, "S41", steps)).toBe(true);
    expect(isMine(4, true, "S41", steps)).toBe(false);
    expect(isMine(4, true, "S02", steps)).toBe(true);
    expect(isMine("end", true, "S41", steps)).toBe(true);
  });
});

describe("fast forward: what to answer", () => {
  it("takes the first answer that stays on the happy path", () => {
    const options = [
      answer("cancel", "Cancel the case"),
      answer("release", "Release"),
      answer("x", "Other"),
    ];
    expect(expectedAnswer(options)?.status).toBe("release");
    expect(expectedAnswer([answer("fail", "Fail")])?.status).toBe("fail");
    expect(expectedAnswer([])).toBeUndefined();
  });
  it("gives the answer the identifiers, the data and the note it asks for", () => {
    const t = task({
      answer_options: [
        answer("issued", "HIN issued", {
          ask_identifiers: ["hin"],
          ask_data: "hibcc_result",
          requires_note: true,
        }),
      ],
      context: { "Legal name": "Patel Ophthalmology" },
    });
    const plan = planTask(t, "C_MIMS05", null);
    expect(plan).toMatchObject({
      kind: "answer",
      input: {
        taskId: "t1",
        answer: "issued",
        identifiers: { hin: "HINCMIMS05" },
        values: { hibcc_result: { legal_name: "Patel Ophthalmology" } },
        note: FAST_FORWARD_NOTE,
      },
    });
  });
  it("asks for an owner when the answer names one, and skips a task that only waits for an event", () => {
    const owned = task({
      answer_options: [
        answer("assign", "Assign", { ask_owner: true, owner_role: "onboarding.specialist" }),
      ],
    });
    expect(planTask(owned, "C_X", null)).toEqual({
      kind: "need_owner",
      role: "onboarding.specialist",
    });
    expect(planTask(owned, "C_X", "u1")).toMatchObject({
      kind: "answer",
      input: { ownerUserUid: "u1" },
    });
    expect(planTask(task({}), "C_X", null)).toEqual({ kind: "skip" });
  });
  it("uploads for a customer task that asks for a document", () => {
    const up = task({
      role: "primary",
      user_type: "external",
      context: { "Document type": "w_9" },
    });
    expect(uploadOf(up)).toEqual({ documentType: "w_9", fileName: "w_9.pdf" });
    expect(uploadOf(task({}))).toBeNull();
  });
});

describe("fast forward: the outside events", () => {
  const base = {
    instances: steps,
    target: 4 as const,
    reached: false,
    firedAt: new Map<string, number>(),
    tick: 1,
  };
  it("fires what a started step waits for, not the reminder or the bounce", () => {
    const expected = [
      offer("portal.customer.signed_in", ["S02"]),
      offer("okta.invitation.bounced", ["S02"]),
      offer("workflow.timer.due", ["S02"]),
      offer("portal.credit_guarantee.declined", ["S02"]), // the happy path signs every document
      offer("docusign.document.declined", ["S02"]),
    ];
    expect(eventsToFire({ ...base, expected }).map((o) => o.event_type)).toEqual([
      "portal.customer.signed_in",
    ]);
  });
  it("does not fire an event again at once, and leaves the target's own steps alone", () => {
    const expected = [
      offer("portal.customer.signed_in", ["S02"]),
      offer("docusign.signature.checked", ["S41"]),
    ];
    const fired = new Map([["portal.customer.signed_in||{}|{}", 1]]);
    expect(eventsToFire({ ...base, expected, firedAt: fired, tick: 2, reached: true })).toEqual([]);
    expect(
      eventsToFire({ ...base, expected, firedAt: fired, tick: 8, reached: true }).map(
        (o) => o.event_type,
      ),
    ).toEqual(["portal.customer.signed_in"]);
  });
});

describe("fast forward: when to stop", () => {
  const state = { tick: 5, reachedAtTick: null as number | null, quiet: 0, idle: 0 };
  it("stops when the case is closed or cancelled", () => {
    expect(
      verdictAfter({ target: "end", caseStatus: "complete", reached: false, moves: 1, state }),
    ).toEqual({ done: true, reason: "closed" });
    expect(
      verdictAfter({ target: 4, caseStatus: "cancelled", reached: false, moves: 1, state }),
    ).toEqual({ done: true, reason: "ended" });
  });
  it("stops once the target has started and the earlier steps are quiet, or after a few ticks", () => {
    expect(
      verdictAfter({
        target: 4,
        caseStatus: "active",
        reached: true,
        moves: 0,
        state: { ...state, reachedAtTick: 5, quiet: 2 },
      }),
    ).toEqual({ done: true, reason: "reached" });
    expect(
      verdictAfter({
        target: 4,
        caseStatus: "active",
        reached: true,
        moves: 2,
        state: { ...state, tick: 8, reachedAtTick: 5, quiet: 0 },
      }),
    ).toEqual({ done: true, reason: "reached" });
    expect(
      verdictAfter({
        target: 4,
        caseStatus: "active",
        reached: true,
        moves: 2,
        state: { ...state, tick: 6, reachedAtTick: 5 },
      }),
    ).toEqual({ done: false });
  });
  it("stops when nothing can be done for a long time, or it ran too long", () => {
    expect(
      verdictAfter({
        target: "end",
        caseStatus: "active",
        reached: false,
        moves: 0,
        state: { ...state, idle: 20 },
      }),
    ).toEqual({ done: true, reason: "stuck" });
    expect(
      verdictAfter({
        target: "end",
        caseStatus: "active",
        reached: false,
        moves: 1,
        state: { ...state, tick: 400 },
      }),
    ).toEqual({ done: true, reason: "too_long" });
  });
});

describe("openTargets", () => {
  const step = (code: string, name: string, done: boolean) =>
    ({
      code,
      name,
      started_at: "2026-01-01T10:00:00Z",
      done_at: done ? "2026-01-01T11:00:00Z" : null,
    }) as never;
  it("leaves out a step whose steps are all done, keeps the others and the end", () => {
    const values = openTargets([
      step("S01", "Step 1: ON SVOC", true),
      step("S02", "Step 2: Invitation", true),
      step("S03", "Step 3: Customer setup", false),
      step("S31", "Step 3: Intake", true),
    ]).map((t) => t.value);
    expect(values).not.toContain("2");
    expect(values).toContain("3"); // S03 is not done
    expect(values).toContain("4");
    expect(values).toContain("end");
  });
});
