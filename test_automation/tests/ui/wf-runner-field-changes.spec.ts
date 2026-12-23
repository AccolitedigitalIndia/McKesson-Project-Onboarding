import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import { logTime, type WfConsolePage } from "../../support/pages/wf-console-page";
import { SKIP_NO_WORKFLOW_RUNNER, workflowRunnerAvailable } from "../../support/test-data";

// MPL-1067 (BE : MK1-01 : 07) AC2: after the case has started, a change of an opportunity field is recorded.
// Test cases of MPL-1067_Test_Cases.xlsx: TC-1067-005 (recorded), TC-1067-007 (several changes, in order) and
// TC-1067-008 (a field OnBoard does not hold). The console stands in for Salesforce: the change is the event
// salesforce.opportunity.edited sent to the event door, and "recorded" is read from the Inbox of the case.
//
// What the console cannot show: the old and the new value, and the source. The Inbox lists the event, the action it
// triggered (record_values), its status and its time. So TC-1067-005 is checked PARTLY (event recorded and processed).
//
// NOT done: a change after a cancel (TC-009: Cancel is final), a release, a Sales Ops view, clock events.
// WRITES to the target: ONE onboarding ("Test Demo QA <n>") that is never released or cancelled.
//
//   E2E_ENV=dev npx playwright test wf-runner-field-changes --workers=1 --retries=0

const JIRA = { type: "jira", description: "MPL-1067" };
const PREFIX = process.env.E2E_CASE_PREFIX?.trim() || "Test Demo QA";
const EDITED = "salesforce.opportunity.edited";

test.describe("MPL-1067 AC2: an opportunity field change after the case started is recorded", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 240_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);

  let customer = "";

  async function editedRows(wfConsole: WfConsolePage) {
    await wfConsole.selectWorkflow(customer);
    return (await wfConsole.inboxRows()).filter((r) => r.event === EDITED);
  }

  test("[MPL1067-setup] [MPL1067-TC-002] admin starts a case: it is listed and active", async ({ signIn, wfConsole }) => {
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    customer = await wfConsole.nextFreeCustomerName(PREFIX);
    test.info().annotations.push({ type: "customer", description: customer });
    await wfConsole.fireStart(customer);
    await wfConsole.expectWorkflowListed(customer);
    await wfConsole.selectWorkflow(customer);
    await expect(wfConsole.card("Case state")).toContainText(/Status:\s*active/i);
  });

  test("[MPL1067-TC-005] a field change after the start is accepted, recorded in the Inbox and processed", async ({
    signIn,
    wfConsole,
  }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1067-005, partly: salesforce.opportunity.edited with one changed value. The Inbox must list it, with the action record_values, " +
        "processed, and a time. The old value, the new value and the source are NOT shown on the console, so they are not checked.",
    });
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const before = (await editedRows(wfConsole)).length;
    const res = await wfConsole.postEvent(customer, EDITED, { extra: { values: { specialty: "retina" } } });
    test.info().annotations.push({ type: "event door answer", description: `${res.http} ${res.status} ${res.detail}`.trim() });
    expect(res.status).toBe("accepted");
    await expect.poll(async () => (await editedRows(wfConsole)).length, { timeout: 60_000, intervals: [2_000, 5_000] }).toBe(before + 1);
    const row = (await editedRows(wfConsole))[0]!;
    expect(row.action).toContain("record_values");
    expect(row.status).toBe("processed");
    expect(row.error).toBe("");
    expect(logTime(row.received)).toBeGreaterThan(0);
  });

  test("[MPL1067-TC-007] three changes to the same field are all recorded, in order, and the same event twice counts once", async ({
    signIn,
    wfConsole,
  }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const before = (await editedRows(wfConsole)).length;
    for (const v of ["glaucoma", "cornea", "retina"]) {
      const r = await wfConsole.postEvent(customer, EDITED, { extra: { values: { specialty: v } } });
      expect(r.status, `change to ${v}`).toBe("accepted");
    }
    const key = `mpl1067-dup-${Date.now()}`;
    expect((await wfConsole.postEvent(customer, EDITED, { dedupeKey: key, extra: { values: { specialty: "oncology" } } })).status).toBe("accepted");
    expect((await wfConsole.postEvent(customer, EDITED, { dedupeKey: key, extra: { values: { specialty: "oncology" } } })).status).toBe("duplicate");
    // 3 changes + 1 for the event sent twice
    await expect.poll(async () => (await editedRows(wfConsole)).length, { timeout: 60_000, intervals: [2_000, 5_000] }).toBe(before + 4);
    const rows = await editedRows(wfConsole); // newest first
    const times = rows.map((r) => logTime(r.received));
    expect(times, "the Inbox lists the changes newest first").toEqual([...times].sort((a, b) => b - a));
    expect(rows.every((r) => r.status === "processed")).toBe(true);
  });

  test("[MPL1067-TC-008] a change to a field OnBoard does not hold: record what happens", async ({ signIn, wfConsole }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1067-008 (gap G02: which fields OnBoard follows is not defined): a value for a key that is not a data field is sent. " +
        "The answer is RECORDED; the test only requires that the door does not fail with a server error and the case stays active.",
    });
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const res = await wfConsole.postEvent(customer, EDITED, { extra: { values: { mpl_qa_unmapped_field: "x" } } });
    test.info().annotations.push({ type: "event door answer", description: `${res.http} ${res.status} ${res.detail}`.trim() });
    expect(res.http, "no server error").toBeLessThan(500);
    await wfConsole.selectWorkflow(customer);
    await expect(wfConsole.card("Case state")).toContainText(/Status:\s*active/i);
  });
});
