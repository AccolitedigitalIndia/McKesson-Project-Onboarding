import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import type { WfConsolePage } from "../../support/pages/wf-console-page";
import { SKIP_NO_WORKFLOW_RUNNER, workflowRunnerAvailable } from "../../support/test-data";

// MPL-1062 "BE : MK1-01 : 02 : Step 1 Sales review: correct, cancel or release the case"
// (MPL-1062_Test_Cases.xlsx on MPL-1204, TC-1062-001..036). Tag convention: "[MPL1062-TC-nn]" in a title.
//
// What QA offers Sales today (read by hand, no answer submitted): the review page has NO "Correct the
// customer data" action. Its link "Run the lookups again or cancel the case" opens the case's Tasks tab,
// whose task has a Respond dialog with three answers: Release to the customer (the launch), Run the
// lookups again, Cancel the case (a reason is required). Submit sends the answer at once.
//
// WRITES to the target: ONE onboarding ("Test Demo QA <n>") and ONE rerun of its lookups.
// NEVER submitted here: "Release to the customer" (sends the customer's invitation) and "Cancel the
// case" (ends the case). Their fields are only read, then the dialog is closed.
//
// Covered (the cases QA allows today):
//   TC-007  a script in the company name is shown as text     TC-011  a rerun leaves ONE open review task
//   TC-032  nothing reaches the customer before release (the Outbox lists no customer message)
//   TC-006  PARTLY: the lookups run again (the corrected address cannot be sent: there is no form)
//   TC-033  PARTLY: same Outbox check with the HIBCC answer already in (no pricing event fired)
// Blocked / not here: the form cases (001, 002, 003, 005, 009, 010), release (004, 023..031, 034),
// cancel (016..022), the rerun limit (013..015), 018 / 021 / 035 / 036 (no access or tooling).

const JIRA = { type: "jira", description: "MPL-1062" };
const SCRIPT_NAME = "<script>alert(1)</script> Clinic";
const LOOKUPS = ["npi.lookup", "lexisnexis.lookup", "hibcc.lookup"];
// Anything the customer would receive. The lookups and internal steps are not listed here.
const CUSTOMER_FACING = /invit|email|okta|notify|customer\.(message|notice)/i;

async function lookupRequests(wfConsole: WfConsolePage): Promise<number> {
  return (await wfConsole.outboxRows()).filter((r) => LOOKUPS.includes(r.action)).length;
}

test.describe("MPL-1062 step 1: Sales review (what QA allows today)", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 360_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);

  // E2E_MPL1062_CASE reuses a case already at the Sales review (run one test with --grep, no new case).
  let customer = process.env.E2E_MPL1062_CASE ?? "";
  const alerts: string[] = [];

  test("[MPL1062-TC-07] admin starts a case whose company name holds a script and answers the lookups", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description: "Set-up for TC-1062-007, 011, 032, 033 and the Respond dialog check.",
    });
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    customer = await wfConsole.nextFreeCustomerName("Test Demo QA");
    test.info().annotations.push({ type: "customer", description: customer });
    const values = JSON.parse(await wfConsole.valuesJson.inputValue()) as Record<string, unknown>;
    values.legal_name = SCRIPT_NAME;
    await wfConsole.valuesJson.fill(JSON.stringify(values, null, 2));
    await wfConsole.fireStart(customer);
    await wfConsole.selectWorkflow(customer);
    await wfConsole.answerLookup("LexisNexis", "Found");
    await wfConsole.answerLookup("HIBCC", "Found", "HIN1234");
  });

  test("[MPL1062-TC-07] the script is shown as text, none runs, and Sales has one review task", async ({
    signIn,
    salesReview,
    page,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1062-007. Partly checked: no browser alert fires on the review page or the Tasks tab, and the page " +
        "shows the text literally when it shows the name at all. Whether the name is shown there is recorded.",
    });
    test.skip(!customer, "the case was not started");
    page.on("dialog", async (d) => {
      alerts.push(d.message());
      await d.dismiss();
    });
    await signIn({ passwordUser: "sales" });
    await salesReview.waitForReviewTask(customer);
    expect(await salesReview.reviewRowCount(customer)).toBe(1);
    await salesReview.openReview(customer);
    const shown = (await page.locator("main").innerText()).includes(SCRIPT_NAME);
    test.info().annotations.push({
      type: "legal name",
      description: shown ? "shown on the review page as text" : "not shown on the review page",
    });
    await salesReview.openTasksTab();
    expect(alerts, "a script ran in the page").toEqual([]);
    expect(await page.locator("script", { hasText: "alert(1)" }).count()).toBe(0);
  });

  test("Respond offers release, rerun and cancel; cancel needs a reason (nothing is submitted)", async ({
    signIn,
    salesReview,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "Reads the review task's Respond dialog (AC6, AC8 screens). Release and rerun take an optional note, " +
        "cancel a required reason. Submit is NOT pressed: it would release or cancel the case.",
    });
    test.skip(!customer, "the case was not started");
    await signIn({ passwordUser: "sales" });
    await salesReview.waitForReviewTask(customer);
    await salesReview.openReview(customer);
    await salesReview.openTasksTab();
    await salesReview.openRespond();
    const dialog = salesReview.respondDialog();
    // Nothing is preselected: a click on Submit alone must not release the case.
    for (const answer of ["Release to the customer (the launch)", "Run the lookups again", "Cancel the case"] as const) {
      await expect(salesReview.answerRadio(answer)).not.toBeChecked();
    }
    // Submit is not disabled; with no answer it is refused and the dialog stays open.
    await expect(dialog.getByRole("button", { name: "Submit", exact: true })).toBeEnabled();
    await salesReview.submitWithoutAnswer();
    await expect(dialog.getByText(/required/i).first()).toBeVisible();
    await expect(dialog).toBeVisible();
    // The X closes the dialog (checked here once; the other closes use its Cancel button).
    await salesReview.closeRespondWithX();
    await salesReview.openRespond();
    await expect(salesReview.answerRadio("Release to the customer (the launch)")).toBeVisible();
    await expect(salesReview.answerRadio("Run the lookups again")).toBeVisible();
    await expect(salesReview.answerRadio("Cancel the case")).toBeVisible();
    await salesReview.answerRadio("Release to the customer (the launch)").check();
    await expect(dialog.getByText("Note (optional)")).toBeVisible();
    await salesReview.answerRadio("Run the lookups again").check();
    await expect(dialog.getByText("Note (optional)")).toBeVisible();
    await salesReview.answerRadio("Cancel the case").check();
    await expect(dialog.getByText("Reason", { exact: true })).toBeVisible();
    await expect(dialog.getByText("Required. Saved to the audit trail.")).toBeVisible();
    await salesReview.closeRespond();
    await expect(salesReview.respondButton()).toBeVisible();
  });

  test("[MPL1062-TC-32] before release nothing to the customer is queued (TC-033 partly: HIBCC HIN is in)", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1062-032 / 033. Partly checked: the console Outbox lists the lookups and no customer message or " +
        "invitation. The customer mailbox and Okta cannot be read from here, and no pricing event is fired.",
    });
    test.skip(!customer, "the case was not started");
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(customer);
    const rows = await wfConsole.outboxRows();
    expect(rows.map((r) => r.action).filter((a) => CUSTOMER_FACING.test(a))).toEqual([]);
    expect(await lookupRequests(wfConsole)).toBe(3);
  });

  test("[MPL1062-TC-11] Run the lookups again: the lookups run again and ONE review task is open", async ({
    signIn,
    salesReview,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1062-011 and 006 (partly). Sales answers 'Run the lookups again' (note only, no corrected data: the " +
        "form is not on QA). Expected: six lookup requests in the Outbox, the lookups answered again, then one " +
        "review row for the case, and still nothing queued for the customer.",
    });
    test.skip(!customer, "the case was not started");
    await signIn({ passwordUser: "sales" });
    await salesReview.waitForReviewTask(customer);
    await salesReview.openReview(customer);
    await salesReview.openTasksTab();
    await salesReview.openRespond();
    await salesReview.submitRerun("QA: rerun check for MPL-1062");

    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(customer);
    await expect.poll(() => lookupRequests(wfConsole), { timeout: 120_000, intervals: [3_000, 5_000] }).toBe(6);
    // Reading the Outbox leaves the console on that tab; the lookup cards are on the Workflows tab.
    await wfConsole.selectWorkflow(customer);
    await wfConsole.answerLookup("LexisNexis", "Found");
    await wfConsole.answerLookup("HIBCC", "Found", "HIN1234");
    const rows = await wfConsole.outboxRows();
    expect(rows.map((r) => r.action).filter((a) => CUSTOMER_FACING.test(a))).toEqual([]);

    await signIn({ passwordUser: "sales" });
    await salesReview.waitForReviewTask(customer);
    expect(await salesReview.reviewRowCount(customer)).toBe(1);
    await salesReview.openReview(customer);
    await salesReview.openTasksTab();
    await expect(salesReview.respondButton()).toHaveCount(1);
  });
});
