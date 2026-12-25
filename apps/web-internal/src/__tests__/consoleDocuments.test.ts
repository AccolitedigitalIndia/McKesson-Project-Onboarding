import { describe, expect, it } from "vitest";
import { fileFor, teamDocumentRows } from "../lib/consoleDocuments";

const facts = (on: string[]) =>
  Object.fromEntries(
    [
      "t_lic_submitted",
      "d_lic_pending",
      "d_lic_passed",
      "d_lic_failed",
      "t_ap_submitted",
      "d_ap_pending",
      "d_ap_passed",
      "d_ap_failed",
    ].map((k) => [k, on.includes(k)]),
  );

describe("the documents of the team intakes", () => {
  it("shows where each document stands, as the playback page words it", () => {
    const rows = teamDocumentRows(facts(["t_lic_submitted", "d_ap_pending", "t_ap_submitted"]));
    expect(rows.map((r) => r.standing)).toEqual(["waiting", "validating"]);
    expect(teamDocumentRows(facts([])).map((r) => r.standing)).toEqual(["not_asked", "not_asked"]);
    expect(teamDocumentRows(facts(["d_lic_passed"]))[0]!.standing).toBe("passed");
    expect(teamDocumentRows(facts(["d_lic_failed", "t_lic_submitted"]))[0]!.standing).toBe(
      "failed",
    );
  });

  it("shows nothing for a workflow that has no such documents", () => {
    expect(teamDocumentRows({ other_fact: true })).toEqual([]);
  });

  it("names a file the simulated check fails when a validation must fail", () => {
    expect(fileFor("voided_check", true)).toBe("voided_check.pdf");
    expect(fileFor("voided_check", false)).toContain("bad");
  });
});
