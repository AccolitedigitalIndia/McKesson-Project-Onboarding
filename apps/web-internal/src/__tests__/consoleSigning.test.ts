import type { WfTask } from "@mckesson/api-types";
import { describe, expect, it } from "vitest";

import { signingRows } from "../lib/consoleSigning";

const task = (step: string, title: string) => ({ task_id: step, step, title }) as WfTask;

describe("signingRows", () => {
  it("lists every document of a packet whose signer task is open", () => {
    const rows = signingRows({}, [task("S45", "Signer: sign the GPO forms in DocuSign")]);
    expect(rows.map((r) => r.documentType)).toEqual([
      "gpo_enrollment_form",
      "declaration_merck",
      "declaration_pfizer",
    ]);
    expect(rows.every((r) => r.step === "S45")).toBe(true);
  });

  it("leaves out a document signed and waiting for the check, or confirmed", () => {
    const rows = signingRows(
      { sg_credit_application_pending: true, sg_personal_guarantee_signed: true },
      [task("S42", "Signer: sign the Credit forms in DocuSign")],
    );
    expect(rows).toEqual([]);
  });

  it("lists nothing when no signer task is open", () => {
    expect(signingRows({}, [task("S41", "Credit review of the customer's data")])).toEqual([]);
  });
});
