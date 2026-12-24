import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import {
  NPI_IN_REGISTRY,
  NPI_NOT_IN_REGISTRY,
  SKIP_NO_WORKFLOW_RUNNER,
  workflowRunnerAvailable,
} from "../../support/test-data";

// MPL-1061 "BE : MK1-01 : 01 : Step 1 workflow: from the Secure VOC event to the Sales review task".
// Test cases: MPL-1061_Test_Cases.xlsx on MPL-1203 (TC-1061-001..057). The tag "[MPL1061-TC-nn]" in a
// title ties a test to its workbook case, so `npm run report:tc -- MPL1061 1-57` lists every case
// with its result and shows the others as "Not automated".
//
// Run on dev, where the lookups are answered by hand in the Workflow Test Console and Sales has a
// working "Review & Release" (E2E_ENV=dev OKTA_CLEANUP=off). Staff sign in with the temporary
// password bypass; Sales needs E2E_PW_STAFF_SALES (and E2E_PW_STAFF_SALES_PASSWORD when it is not the
// shared password).
//
// WRITES to the target: each run starts TWO onboardings ("Test Demo QA <n>", the next free numbers)
// and answers their lookups. Nothing is released: "Start Onboarding" is never pressed (it sends the
// customer's invitation), and no override is saved. Serial, no retries: later tests use the cases
// made by the first ones.
//
// Covered here (the cases the console and the Sales screens allow today):
//   TC-009  happy path to the Sales review task          TC-036  HIBCC answers with a HIN
//   TC-040  the case does not wait for a missing HIN     TC-043  all sources answered: no Not enriched marker
//   TC-053  the review offers release / rerun / cancel   TC-030  override with an empty reason is refused
//   TC-031  override with a spaces-only reason is refused
// Not covered yet (see the mapping notes): the Inbox / Outbox cases (001, 003, 008, 011, 018, 032, 033,
// 039, 055), the missing-fields cases (019..022, 026..029) and the cases that need a mock we do not
// have (timeouts, conflicts, raw events, an injected error).
//
// TC-030 / 031 are checked on the Override of a lookup issue (the NPI "Not found" card), which is the
// override Sales has on dev today. The same AC on the missing-fields task is still to be checked (C group).
// So case B starts with an NPI the registry does not know (NPI_NOT_IN_REGISTRY), and case A, the happy path,
// with one it knows (NPI_IN_REGISTRY): since dev #182 the console's own default is a random registry NPI.

const CUSTOMER_PREFIX = "Test Demo QA";
const JIRA = { type: "jira", description: "MPL-1061" };

test.describe("MPL-1061 step 1: Secure VOC event to the Sales review task", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 300_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);

  // Case A: NPI found, LexisNexis Found, HIBCC Found with a HIN. Case B: NPI, LexisNexis and HIBCC not found.
  let caseA = "";
  let caseB = "";

  test("[MPL1061-TC-36] admin starts case A and answers HIBCC with a HIN (LexisNexis found too)", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-036: HIBCC returns one HIN. Partly checked: the console takes the HIN and the case goes on; " +
        "where the HIN is stored is not shown in the UI (to check in the Inbox / case data).",
    });
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    caseA = await wfConsole.nextFreeCustomerName(CUSTOMER_PREFIX);
    test.info().annotations.push({ type: "customer A", description: caseA });
    await wfConsole.fireStart(caseA, { npi: NPI_IN_REGISTRY });
    await wfConsole.selectWorkflow(caseA);
    await wfConsole.answerLookup("LexisNexis", "Found");
    await wfConsole.answerLookup("HIBCC", "Found", "HIN1234");
  });

  test("[MPL1061-TC-09] case A reaches Sales as exactly one review task", async ({ signIn, salesReview }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-009: end to end happy path. One case, the lookups finished, Sales gets ONE review task. " +
        "Partly checked: the case is listed once for Sales with Review & Release; the review table is read in TC-043.",
    });
    test.skip(!caseA, "case A was not started");
    await signIn({ passwordUser: "sales" });
    await salesReview.waitForReviewTask(caseA);
    expect(await salesReview.reviewRowCount(caseA)).toBe(1);
  });

  test("[MPL1061-TC-40] admin starts case B and answers LexisNexis and HIBCC with Not found", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "Set-up for TC-1061-040 (HIBCC finds no HIN, case does not wait), 043, 053, 030 and 031.",
    });
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    caseB = await wfConsole.nextFreeCustomerName(CUSTOMER_PREFIX);
    test.info().annotations.push({ type: "customer B", description: caseB });
    await wfConsole.fireStart(caseB, { npi: NPI_NOT_IN_REGISTRY });
    await wfConsole.selectWorkflow(caseB);
    await wfConsole.answerLookup("LexisNexis", "Not found");
    await wfConsole.answerLookup("HIBCC", "Not found");
  });

  test("[MPL1061-TC-40] case B reaches Sales although HIBCC found no HIN", async ({ signIn, salesReview }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-040: the join completes and the Sales review task is raised while no HIN is held. " +
        "The HIN request itself is read in the Outbox (TC-039, not in this spec yet).",
    });
    test.skip(!caseB, "case B was not started");
    await signIn({ passwordUser: "sales" });
    await salesReview.waitForReviewTask(caseB);
  });

  test("[MPL1061-TC-43, 53] the review page shows no Not enriched marker and offers release, rerun and cancel", async ({
    signIn,
    salesReview,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-043: every source answered, so the case is not marked Not enriched. " +
        "TC-1061-053: the review offers Start Onboarding (release) and 'Run the lookups again or cancel the case'. " +
        "Nothing is pressed: Start Onboarding would send the customer's invitation.",
    });
    test.skip(!caseB, "case B was not started");
    await signIn({ passwordUser: "sales" });
    await salesReview.waitForReviewTask(caseB);
    await salesReview.openReview(caseB);

    await test.step("TC-043: no Not enriched marker", async () => {
      await expect(salesReview.notEnrichedMarker()).toHaveCount(0);
    });
    await test.step("TC-053: release, rerun the lookups or cancel are offered", async () => {
      await expect(salesReview.releaseButton()).toBeVisible();
      await expect(salesReview.otherAnswers()).toBeVisible();
    });
  });

  test("[MPL1061-TC-30, 31] an override with an empty or spaces-only reason is refused", async ({
    signIn,
    salesReview,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-030 and 031 (AC9), checked on the Override of an open lookup issue. The reason box stays empty, " +
        "then holds only spaces: 'Add a reason.' shows, the drawer stays open, the case still has its open issue.",
    });
    test.skip(!caseB, "case B was not started");
    await signIn({ passwordUser: "sales" });
    await salesReview.waitForReviewTask(caseB);
    await salesReview.openReview(caseB);

    await salesReview.overrideButton().click();
    await expect(salesReview.overrideDialog).toBeVisible();

    for (const [label, reason] of [
      ["empty", ""],
      ["spaces only", "    "],
    ] as const) {
      await test.step(`${label}: refused with "Add a reason."`, async () => {
        await salesReview.reasonBox.fill(reason);
        await salesReview.overrideConfirm.click();
        await expect(salesReview.reasonError).toBeVisible();
        await expect(salesReview.reasonBox).toHaveAttribute("aria-invalid", "true");
        await expect(salesReview.overrideDialog).toBeVisible();
      });
    }
  });
});
