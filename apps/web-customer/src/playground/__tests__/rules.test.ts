import { describe, expect, it } from "vitest";
import { ASKS, SEED_CONTACTS, SIGN_DOCS, defaultTasksForRole, stepApplies } from "../data/journey";
import { PERSONAS } from "../data/personas";
import { FEATURES } from "../flags";
import { askProblem } from "../ui/cards";
import { progressPercent, stepStatus, type CoreState } from "../derive";

const base = (): CoreState => ({
  answers: {},
  docs: {},
  contacts: SEED_CONTACTS,
  signed: {},
  submitted: false,
  done: {},
  scenarios: {
    rejectedDoc: false,
    wrongDoc: false,
    envelopeResent: false,
    accountReady: true,
    returning: false,
    teamAdded: false,
  },
});

describe("playground rules", () => {
  it("has the seven roles in the agreed order", () => {
    expect(PERSONAS.map((p) => p.role)).toEqual([
      "Primary contact",
      "Finance / accounting",
      "Business operations",
      "Regulatory",
      "Credit authorized signatory",
      "GPO authorized signatory",
      "Manufacturer authorized signatory",
    ]);
  });

  it("keeps CSMP, DUA, PCD and HealthMart behind a flag that is off by default", () => {
    expect(FEATURES.nonPilotForms).toBe(false);
    expect(SIGN_DOCS.some((d) => /csmp|dua|pcd|healthmart/i.test(d.id))).toBe(false);
  });

  it("shows steps only when the answers call for them", () => {
    expect(stepApplies("attestation", {})).toBe(false);
    expect(stepApplies("attestation", { licenseAddr: { value: "No", state: "answered" } })).toBe(
      true,
    );
    expect(stepApplies("gpo-sign", { gpo: { value: "Yes", state: "answered" } })).toBe(true);
  });

  it("validates the GLN in plain language and treats it as a blocker", () => {
    const gln = ASKS.find((a) => a.id === "gln")!;
    const p = askProblem(gln, { value: "12345", state: "answered" });
    expect(p?.blocker).toBe(true);
    expect(p?.message).toMatch(/13 digits/);
    expect(askProblem(gln, { value: "0850012345674", state: "answered" })).toBeNull();
  });

  it("never blocks on 'I don't have this'", () => {
    const gln = ASKS.find((a) => a.id === "gln")!;
    expect(askProblem(gln, { value: "", state: "dontHave" })).toBeNull();
  });

  it("uses the workshop board defaults for task assignment", () => {
    expect(defaultTasksForRole("Regulatory")).toEqual(["Purchasing", "Licensing"]);
    expect(defaultTasksForRole("Finance")).toContain("Rebate processing");
    expect(defaultTasksForRole("Finance")).not.toContain("Licensing");
  });

  it("only returns customer-facing statuses", () => {
    const s = base();
    const allowed = ["Not started", "In progress", "Waiting on you", "Waiting on McKesson", "Done"];
    for (const p of PERSONAS)
      for (const st of p.portalSteps) expect(allowed).toContain(stepStatus(st, s));
  });

  it("holds the GPO packet until the account number and HIN exist", () => {
    const s = base();
    s.scenarios.accountReady = false;
    expect(stepStatus("gpo-sign", s)).toBe("Waiting on McKesson");
    s.scenarios.accountReady = true;
    expect(stepStatus("gpo-sign", s)).toBe("Waiting on you");
  });

  it("reports progress between 0 and 100", () => {
    const pct = progressPercent("primary", base());
    expect(pct).toBeGreaterThanOrEqual(0);
    expect(pct).toBeLessThanOrEqual(100);
  });
});
