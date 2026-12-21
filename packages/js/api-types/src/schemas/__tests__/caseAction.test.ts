import { describe, expect, it } from "vitest";
import { CaseDoorInputSchema, CaseDoorResultSchema } from "../caseAction";
import * as root from "../../index";
import { CaseViewSchema } from "../caseView";

const CASE = "0b6f2a4e-8c1d-4f3a-9e7b-2d5c6a1f0e34";

describe("case action schemas", () => {
  it("accepts a hold with a reason", () => {
    const parsed = CaseDoorInputSchema.parse({
      action: "hold",
      reason: "customer_request",
      note: "waiting",
    });
    expect(parsed.action).toBe("hold");
  });

  it("refuses a hold with no reason", () => {
    expect(() => CaseDoorInputSchema.parse({ action: "hold" })).toThrow();
  });

  it("accepts a resume with no reason", () => {
    expect(CaseDoorInputSchema.parse({ action: "resume" }).action).toBe("resume");
  });

  it("refuses a resume with a note (the runner would not keep it)", () => {
    expect(() => CaseDoorInputSchema.parse({ action: "resume", note: "back" })).toThrow();
  });

  it("refuses answer_task without task_id", () => {
    expect(() => CaseDoorInputSchema.parse({ action: "answer_task", answer: "ok" })).toThrow();
  });

  it("refuses an unknown action", () => {
    expect(() => CaseDoorInputSchema.parse({ action: "delete" })).toThrow();
  });

  it("accepts answer_task with uuid ids and refuses ids that are not uuids", () => {
    const task_id = "5f0c3c6e-1d2a-4b8e-9a51-0e4c7b2f9d10";
    expect(CaseDoorInputSchema.parse({ action: "answer_task", task_id }).action).toBe(
      "answer_task",
    );
    expect(() => CaseDoorInputSchema.parse({ action: "answer_task", task_id: "t1" })).toThrow();
    expect(() =>
      CaseDoorInputSchema.parse({ action: "answer_task", task_id, owner_user_uid: "u1" }),
    ).toThrow();
  });

  it("reads the result", () => {
    expect(
      CaseDoorResultSchema.parse({ case_id: CASE, action: "cancel", accepted: true }).accepted,
    ).toBe(true);
  });

  it("does not shadow the queue's camelCase assign/release result at the package root", () => {
    // `CaseActionResultSchema` is the Command Center assign/release answer (queue.ts).
    expect(root.CaseActionResultSchema.parse({ caseId: "c13", ownerId: "stf-avery" })).toEqual({
      caseId: "c13",
      ownerId: "stf-avery",
    });
    expect(root.CaseDoorResultSchema).toBe(CaseDoorResultSchema);
  });

  it("reads a full case view with a detail block", () => {
    const view = CaseViewSchema.parse({
      mode: "full",
      case_id: "c1",
      header: {},
      fields: [],
      detail: {
        status: "on_hold",
        status_reason: "customer_request",
        released: false,
        readiness: "missing_fields",
        missing_fields: ["dea_number"],
        lookups: [{ source: "npi", answered: true, not_enriched: false, matched: true }],
        notes: [],
      },
    });
    expect(view.detail?.lookups[0]?.source).toBe("npi");
    expect(view.detail?.hin).toBeNull();
  });
});
