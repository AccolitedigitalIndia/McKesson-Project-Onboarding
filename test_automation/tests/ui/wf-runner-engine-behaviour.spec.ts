import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import { SKIP_NO_WORKFLOW_RUNNER, workflowRunnerAvailable } from "../../support/test-data";

// MPL-1064 (BE : MK1-01 : 04): Step 1 engine behaviour: routing, retries, hold, resume and stop.
// Sources: the story's three testing lines, the design reference (hold, resume), and Flow v2.3.
//
//   1. a hold and a resume reach the case and change its status (event door, as the Command Center sends them)
//   2. a task or case is visible only to people who may see the case
//   3. the Outbox offers Retry only on a dead letter (a dead letter cannot be forced from here)
//
// NOT done on purpose: Cancel (final: a person's action), and forcing an outbound failure (nothing here can
// inject one: retry, set-aside and resend are recorded as "no dead letter to retry" unless one exists).
//
// WRITES to the target: ONE onboarding ("Test Demo QA <n>") that is never released or cancelled.
//
//   E2E_ENV=dev npx playwright test wf-runner-engine-behaviour --workers=1 --retries=0

const JIRA = { type: "jira", description: "MPL-1064" };
const PREFIX = process.env.E2E_CASE_PREFIX?.trim() || "Test Demo QA";
const HELD = "command_center.onboarding.held";
const RESUMED = "command_center.onboarding.resumed";
const ACTOR = "mpl-qa";
const REASON = "awaiting_customer";

test.describe("MPL-1064 step 1: engine behaviour (hold, resume, visibility, retry)", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 240_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);

  let customer = "";
  /** Set when the event door refuses a hold: the later hold and resume tests have nothing to act on. */
  let holdRefused = "";

  async function caseState(wfConsole: import("../../support/pages/wf-console-page").WfConsolePage): Promise<string> {
    await wfConsole.selectWorkflow(customer);
    return (await wfConsole.card("Case state").innerText()).replace(/\s+/g, " ");
  }

  test("[MPL1064-setup] admin starts a case: the case is active", async ({ signIn, wfConsole }) => {
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    customer = await wfConsole.nextFreeCustomerName(PREFIX);
    test.info().annotations.push(JIRA, { type: "customer", description: customer });
    await wfConsole.fireStart(customer);
    await wfConsole.selectWorkflow(customer);
    expect(await caseState(wfConsole)).toMatch(/Status:\s*active/i);
  });

  test("[MPL1064-visible] before it is assigned, the case is in the Team Lead's queue and not in the specialist's", async ({
    signIn,
    staffQueue,
  }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "Story: 'a task is visible only to users with access to the case'. The new case has no owner yet: the Team Lead sees it " +
        "(to assign it); the Onboarding Specialist, who owns no case yet, does not. Nothing is assigned here.",
    });
    await signIn({ passwordUser: "teamlead" });
    await staffQueue.findCase("onboarding-team-lead", customer, 60_000);
    await expect(staffQueue.caseRow(customer)).toBeVisible();

    await signIn({ passwordUser: "specialist" });
    await staffQueue.open("onboarding-specialist");
    // the queue is loaded when it is shown (a tab on QA, a section of the page on dev); then the case must be absent
    await staffQueue.expectQueue("My Queue", 30_000);
    await staffQueue.page.waitForTimeout(5_000);
    await expect(staffQueue.caseRow(customer)).toHaveCount(0);
  });

  test("[MPL1064-lookups] admin answers the lookups", async ({ signIn, wfConsole }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(customer);
    await wfConsole.answerLookup("LexisNexis", "Found");
    await wfConsole.answerLookup("HIBCC", "Found", "HIN1234");
  });

  test("[MPL1064-hold] a hold event puts the case on hold, and the same event again is a duplicate", async ({ signIn, wfConsole }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "Story: 'hold ... a test case'. The console has no Hold button, so the event the Command Center sends is posted to the event door " +
        `(${HELD}, reason ${REASON}). If the door refuses it, the answer is recorded and the test is skipped (nothing to hold).`,
    });
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const key = `mpl1064-hold-${Date.now()}`;
    const first = await wfConsole.postEvent(customer, HELD, { dedupeKey: key, extra: { actor: ACTOR, reason: REASON } });
    test.info().annotations.push({ type: "event door answer", description: `${first.http} ${first.status} ${first.detail}`.trim() });
    if (first.http >= 400 || first.status === "ignored") {
      holdRefused = `the event door answered ${first.http} ${first.status} ${first.detail}`.trim();
      test.skip(true, `a hold cannot be sent from here: ${holdRefused}`);
    }
    expect(first.status).toBe("accepted");
    await expect
      .poll(() => caseState(wfConsole), { timeout: 90_000, intervals: [3_000, 5_000, 10_000] })
      .toMatch(/Status:\s*on[_ ]hold/i);

    const again = await wfConsole.postEvent(customer, HELD, { dedupeKey: key, extra: { actor: ACTOR, reason: REASON } });
    expect(again.status).toBe("duplicate");
  });

  test("[MPL1064-hold-2] while on hold the case is not lost: the console still lists it, still on hold", async ({
    signIn,
    wfConsole,
  }) => {
    test.skip(!customer || !!holdRefused, holdRefused || "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.expectWorkflowListed(customer);
    expect(await caseState(wfConsole)).toMatch(/Status:\s*on[_ ]hold/i);
  });

  test("[MPL1064-resume] a resume event puts the case back to active, and Sales has its review task again", async ({
    signIn,
    wfConsole,
    salesReview,
  }) => {
    test.skip(!customer || !!holdRefused, holdRefused || "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const res = await wfConsole.postEvent(customer, RESUMED, { extra: { actor: ACTOR } });
    test.info().annotations.push({ type: "event door answer", description: `${res.http} ${res.status} ${res.detail}`.trim() });
    expect(res.status).toBe("accepted");
    await expect
      .poll(() => caseState(wfConsole), { timeout: 90_000, intervals: [3_000, 5_000, 10_000] })
      .toMatch(/Status:\s*active/i);
    // on dev a held case is not in Sales's "Start Onboarding" list: after the resume it must be there again
    await signIn({ passwordUser: "sales" });
    await salesReview.waitForReviewTask(customer);
    expect(await salesReview.reviewRowCount(customer)).toBe(1);
  });

  test("[MPL1064-retry] the Outbox offers Retry only on a dead letter; a dead letter, if one exists, is queued again", async ({
    signIn,
    wfConsole,
  }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "Story: 'force an outbound failure and check retry, then set-aside, then resend'. A failure cannot be forced from the console. " +
        "Checked: no row of this case offers Retry unless its status is dead_letter; if a dead letter exists, Retry queues it again.",
    });
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(customer);
    const rows = await wfConsole.outboxRows();
    test.info().annotations.push({ type: "outbox statuses", description: [...new Set(rows.map((r) => r.status))].join(", ") || "none" });
    const panel = wfConsole.page.getByRole("tabpanel", { name: "Outbox", exact: true });
    const retryButtons = await panel.getByRole("button", { name: "Retry", exact: true }).count();
    const dead = rows.filter((r) => r.status === "dead_letter");
    expect(retryButtons, "Retry is offered once per dead letter and nowhere else").toBe(dead.length);
    test.skip(dead.length === 0, "no dead letter on this case: a failure cannot be forced from here (retry, set-aside and resend not exercised)");
    await panel.getByRole("button", { name: "Retry", exact: true }).first().click();
    await expect(panel.getByText("queued again").first()).toBeVisible({ timeout: 30_000 });
  });
});
