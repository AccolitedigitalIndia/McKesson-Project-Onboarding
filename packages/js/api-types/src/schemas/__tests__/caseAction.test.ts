import { describe, expect, it } from "vitest";
import { CaseActionInputSchema, CaseActionResultSchema } from "../caseAction";
import { CaseViewSchema } from "../caseView";

describe("case action schemas", () => {
  it("accepts a hold with a reason", () => {
    const parsed = CaseActionInputSchema.parse({
      action: "hold",
      reason: "customer_request",
      note: "waiting",
    });
    expect(parsed.action).toBe("hold");
  });

  it("refuses a hold with no reason", () => {
    expect(() => CaseActionInputSchema.parse({ action: "hold" })).toThrow();
  });

  it("accepts a resume with no reason", () => {
    expect(CaseActionInputSchema.parse({ action: "resume" }).action).toBe("resume");
  });

  it("refuses answer_task without task_id", () => {
    expect(() => CaseActionInputSchema.parse({ action: "answer_task", answer: "ok" })).toThrow();
  });

  it("refuses an unknown action", () => {
    expect(() => CaseActionInputSchema.parse({ action: "delete" })).toThrow();
  });

  it("reads the result", () => {
    expect(
      CaseActionResultSchema.parse({ case_id: "c1", action: "cancel", accepted: true }).accepted,
    ).toBe(true);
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
