/** The documents of the team intake forms (Step 3 of flow v2.4) and where each one stands, as the playback
 *  page shows it: Waiting for upload, Validation in progress, Passed, Validation failed: upload again.
 *  Read from the facts of the case (the draft workflow defines d_<team>_pending, _passed and _failed). */
export interface TeamDocument {
  team: string;
  step: string;
  documentType: string;
  name: string;
  submittedFact: string;
  pendingFact: string;
  passedFact: string;
  failedFact: string;
}

export const TEAM_DOCUMENTS: readonly TeamDocument[] = [
  {
    team: "Licensing and compliance",
    step: "S31",
    documentType: "state_license_copy",
    name: "State pharmacy licence",
    submittedFact: "t_lic_submitted",
    pendingFact: "d_lic_pending",
    passedFact: "d_lic_passed",
    failedFact: "d_lic_failed",
  },
  {
    team: "Accounts payable",
    step: "S32",
    documentType: "voided_check",
    name: "Voided cheque",
    submittedFact: "t_ap_submitted",
    pendingFact: "d_ap_pending",
    passedFact: "d_ap_passed",
    failedFact: "d_ap_failed",
  },
];

export type DocumentStanding = "not_asked" | "waiting" | "validating" | "passed" | "failed";

export const STANDING_TEXT: Record<DocumentStanding, string> = {
  not_asked: "Not asked yet: the team answers its questionnaire first",
  waiting: "Waiting for upload",
  validating: "Validation in progress",
  passed: "Passed",
  failed: "Validation failed: upload again",
};

/** The documents the case's facts know about, each with where it stands. Empty for a workflow that has none. */
export function teamDocumentRows(
  facts: Readonly<Record<string, boolean>>,
): { doc: TeamDocument; standing: DocumentStanding }[] {
  return TEAM_DOCUMENTS.filter((doc) => doc.passedFact in facts).map((doc) => {
    let standing: DocumentStanding = "not_asked";
    if (facts[doc.passedFact]) standing = "passed";
    else if (facts[doc.failedFact]) standing = "failed";
    else if (facts[doc.pendingFact]) standing = "validating";
    else if (facts[doc.submittedFact]) standing = "waiting";
    return { doc, standing };
  });
}

/** The file name the simulated check passes, and the one it fails (the checker fails a name with "bad", "fail" or "blurry"). */
export const fileFor = (documentType: string, passes: boolean): string =>
  passes ? `${documentType}.pdf` : `${documentType}_bad.pdf`;
