import { describe, expect, it } from "vitest";
import { CaseDetailSchema } from "../caseView";

const base = {
  status: "active",
  released: false,
  readiness: "pending",
};

describe("CaseDetailSchema: the edge of Step 1 (MPL-1067)", () => {
  it("defaults the new blocks when the runner sends none", () => {
    const detail = CaseDetailSchema.parse(base);
    expect(detail.changes).toEqual([]);
    expect(detail.status_history).toEqual([]);
    expect(detail.clock.state).toBe("not_started");
    expect(detail.clock.waited_seconds).toBe(0);
    expect(detail.handoff).toBeNull();
  });

  it("reads a changed value, the status timeline, the clock and the handoff", () => {
    const detail = CaseDetailSchema.parse({
      ...base,
      released: true,
      changes: [
        {
          field: "est_drug_spend",
          version_no: 2,
          at: "2026-12-21T10:00:00Z",
          source: "sales",
          old_value: "50000",
          new_value: "60000",
        },
        { field: "specialty", version_no: 2, at: "2026-12-21T10:01:00Z", source: "sales" },
      ],
      status_history: [{ from_status: "active", to_status: "on_hold", at: "2026-12-21T11:00:00Z" }],
      clock: {
        state: "stopped",
        started_at: "2026-12-21T09:00:00Z",
        stopped_at: "2026-12-21T12:00:00Z",
        waited_seconds: 1800,
        active_seconds: 9000,
        events: [{ milestone: "step1_paused", effect: "pause", at: "2026-12-21T11:00:00Z" }],
      },
      handoff: {
        released_at: "2026-12-21T12:00:00Z",
        fields: ["legal_name", "specialty"],
        identifiers: ["npi"],
        accounts: 1,
      },
    });
    expect(detail.changes[0].new_value).toBe("60000");
    expect(detail.changes[1].new_value).toBeNull();
    expect(detail.clock.waited_seconds).toBe(1800);
    expect(detail.handoff?.fields).toContain("legal_name");
  });

  it("refuses a clock effect the runner never writes", () => {
    const bad = { ...base, clock: { events: [{ milestone: "m", effect: "reset", at: "x" }] } };
    expect(() => CaseDetailSchema.parse(bad)).toThrow();
  });
});
