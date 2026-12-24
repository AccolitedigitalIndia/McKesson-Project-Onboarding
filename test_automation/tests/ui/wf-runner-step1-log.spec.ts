import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import { logTime } from "../../support/pages/wf-console-page";
import { NPI_NOT_IN_REGISTRY, SKIP_NO_WORKFLOW_RUNNER, workflowRunnerAvailable } from "../../support/test-data";

// MPL-1061 step 1, the cases that are read from the Workflow Test Console's Inbox and Outbox
// (MPL-1061_Test_Cases.xlsx on MPL-1203). Same tag convention as wf-runner-step1.spec.ts:
// "[MPL1061-TC-nn]" in a title ties a test to its workbook case for `npm run report:tc -- MPL1061 1-57`.
//
// WRITES to the target: each run starts TWO onboardings ("Test Demo QA <n>" and one with accents and
// an apostrophe in the name). Nothing is released or overridden. Serial, no retries.
//
// Covered: TC-003 and 008 (Inbox), 006 and 007 (values the console sent), 018, 032, 033 (Outbox before
// the lookups are answered), 035, 039 and 055 (Outbox after), 051 (the comparison table's columns).
// Every test says in its description what it only partly proves.
//
// The first case starts with an NPI the registry does not know (NPI_NOT_IN_REGISTRY), which TC-035
// needs: since dev #182 the console's own default is a random NPI the registry knows.
//
// Not here: TC-011 (the workflow version is not shown on the console) and TC-034 (needs an NPI that
// exists in the public registry: NPI_IN_REGISTRY in test-data; not automated yet).

const JIRA = { type: "jira", description: "MPL-1061" };
const LOOKUPS = ["npi.lookup", "lexisnexis.lookup", "hibcc.lookup"];

test.describe("MPL-1061 step 1: what the Inbox and Outbox show", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 300_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);

  let customer = "";

  test("admin starts a case and does not answer the lookups yet", async ({ signIn, wfConsole }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description: "Set-up: one onboarding, left with LexisNexis and HIBCC waiting for an answer.",
    });
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    customer = await wfConsole.nextFreeCustomerName("Test Demo QA");
    test.info().annotations.push({ type: "customer", description: customer });
    await wfConsole.fireStart(customer, { npi: NPI_NOT_IN_REGISTRY });
    await wfConsole.selectWorkflow(customer);
  });

  test("[MPL1061-TC-18, 32, 33] the Outbox shows the three lookups, started together, and no D&B call", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-018 (NPI, HIBCC and LexisNexis requests are sent), 032 (they start together: queued within 3 s of each " +
        "other; the Outbox shows the queue time, not the moment each call left) and 033 (no D&B call).",
    });
    test.skip(!customer, "no onboarding was started");
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(customer);

    let rows = await wfConsole.outboxRows();
    await expect
      .poll(async () => (rows = await wfConsole.outboxRows()).filter((r) => LOOKUPS.includes(r.action)).length, {
        timeout: 60_000,
      })
      .toBe(3);

    await test.step("TC-018: NPI, LexisNexis and HIBCC were each requested once", async () => {
      expect(rows.filter((r) => LOOKUPS.includes(r.action)).map((r) => r.action).sort()).toEqual([...LOOKUPS].sort());
    });
    await test.step("TC-032: the three were queued together", async () => {
      const times = rows.filter((r) => LOOKUPS.includes(r.action)).map((r) => logTime(r.queued));
      expect(Math.max(...times) - Math.min(...times)).toBeLessThanOrEqual(3_000);
    });
    await test.step("TC-033: no D&B request", async () => {
      expect(rows.filter((r) => /dnb|d&b|dun/i.test(`${r.action} ${r.goesTo}`))).toEqual([]);
    });
  });

  test("[MPL1061-TC-06] the lookups are asked with the legal name and address of the opportunity", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-006, partly: the legal name and the address the console put on the event reach the LexisNexis and HIBCC " +
        "requests unchanged. The other fields (NPI, sites, contact name, phone) are not shown on the console.",
    });
    test.skip(!customer, "no onboarding was started");
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(customer);
    for (const system of ["LexisNexis", "HIBCC"] as const) {
      const text = await wfConsole.lookupContext(system);
      expect(text).toContain(`Legal name: ${customer}`);
      for (const part of ['"line1":"100 Main St"', '"city":"Austin"', '"state":"TX"', '"zip":"78701"']) {
        expect(text).toContain(part);
      }
    }
  });

  test("admin answers LexisNexis and HIBCC with Not found", async ({ signIn, wfConsole }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description: "Set-up for the tests below: both answered Not found (no HIN).",
    });
    test.skip(!customer, "no onboarding was started");
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(customer);
    await wfConsole.answerLookup("LexisNexis", "Not found");
    await wfConsole.answerLookup("HIBCC", "Not found");
  });

  test("[MPL1061-TC-03, 08] the Inbox lists each event once, in order, processed, with a time", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-003 and 008, partly. The Inbox shows events (not the workbook's status names 'Secure VOC received' / " +
        "'Case created'): the start event first, processed, once; the workflow started once; every row processed with no " +
        "error and a time stamp; one lookup answer per source. Overrides and the Sales task are not listed here.",
    });
    test.skip(!customer, "no onboarding was started");
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(customer);
    const rows = await wfConsole.inboxRows();
    test.info().annotations.push({ type: "inbox events", description: rows.map((r) => r.event).reverse().join(" > ") });

    const starts = rows.filter((r) => r.event === "salesforce.opportunity.secure_voc");
    expect(starts).toHaveLength(1);
    expect(starts[0]!.status).toBe("processed");
    // oldest of all: nothing was received before the start event
    expect(Math.min(...rows.map((r) => logTime(r.received)))).toBe(logTime(starts[0]!.received));
    expect(rows.filter((r) => r.event === "onboard.workflow.started")).toHaveLength(1);
    expect(rows.filter((r) => r.event === "adapters.lookup.responded")).toHaveLength(3);
    for (const row of rows) {
      expect(row.received).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/);
      expect(row.status).toBe("processed");
      expect(row.error).toBe("");
    }
  });

  test("[MPL1061-TC-39, 35, 55] no reminder or expiry, NPI not found does not stop the case, nothing goes to the customer", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-039, partly: nothing is scheduled (no reminder, no expiry) and the Outbox holds no timer; a HIN request " +
        "row is looked for and reported (soft check, the action name is not documented). TC-1061-035, partly: the NPI " +
        "lookup is 'done' although the registry did not know the NPI (a registry HTTP 500 cannot be made). TC-1061-055, " +
        "partly: the Outbox has no e-mail, invitation or notification call (the mailbox and Okta are not read).",
    });
    test.skip(!customer, "no onboarding was started");
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(customer);

    await expect(wfConsole.page.getByText("No event is scheduled")).toBeVisible();
    const rows = await wfConsole.outboxRows();
    test.info().annotations.push({ type: "outbox actions", description: rows.map((r) => r.action).reverse().join(", ") });

    await test.step("TC-039: no reminder or expiry in the Outbox; a HIN request is listed", async () => {
      expect(rows.filter((r) => /remind|expir|timer|schedule/i.test(r.action))).toEqual([]);
      expect.soft(rows.some((r) => /hin/i.test(r.action)), "a HIN request row in the Outbox").toBe(true);
    });
    await test.step("TC-035: the NPI lookup finished although the NPI was not found", async () => {
      const npi = rows.find((r) => r.action === "npi.lookup");
      expect(npi?.status).toBe("done");
    });
    await test.step("TC-055: no e-mail, invitation or notification call", async () => {
      expect(rows.filter((r) => /mail|invit|notif|sms|okta/i.test(`${r.action} ${r.goesTo}`))).toEqual([]);
    });
  });

  test("[MPL1061-TC-51] the review page compares the opportunity with each source in a table", async ({
    signIn,
    salesReview,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-051, partly: the Review & release table has the columns Field, Opportunity (Salesforce), Third-party data " +
        "and Check. The comparison screen is still being built (gap G18): per-source columns, and the different " +
        "highlighting of match, difference and new value, are not checked.",
    });
    test.skip(!customer, "no onboarding was started");
    await signIn({ passwordUser: "sales" });
    await salesReview.waitForReviewTask(customer);
    await salesReview.openReview(customer);
    for (const name of ["Field", "Opportunity (Salesforce)", "Third-party data", "Check"]) {
      await expect(salesReview.page.getByRole("columnheader", { name, exact: true })).toBeVisible();
    }
  });

  test("[MPL1061-TC-07] a name with accents and an apostrophe and a 255-character address reach the lookups unchanged", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-007, partly: customer name 'Test Demo QA Müller O'Brien <n>' and a 255-character address line, sent from " +
        "the console, come back unchanged on the LexisNexis lookup. The case, customer and primary-user screens that " +
        "show them in the product are not read.",
    });
    test.skip(!customer, "no onboarding was started");
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const name = await wfConsole.nextFreeCustomerName("Test Demo QA Müller O'Brien");
    test.info().annotations.push({ type: "customer special", description: name });

    const line1 = "A".repeat(255);
    const values = JSON.parse(await wfConsole.valuesJson.inputValue()) as { address: { line1: string } };
    values.address.line1 = line1;
    await wfConsole.valuesJson.fill(JSON.stringify(values, null, 2));

    await wfConsole.fireStart(name);
    await wfConsole.selectWorkflow(name);
    const text = await wfConsole.lookupContext("LexisNexis");
    expect(text).toContain(`Legal name: ${name}`);
    expect(text).toContain(`"line1":"${line1}"`);
  });
});
