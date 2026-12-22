import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import type { WfConsolePage } from "../../support/pages/wf-console-page";
import { SKIP_NO_WORKFLOW_RUNNER, workflowRunnerAvailable } from "../../support/test-data";

// MPL-1061 step 1, AC6 to AC9: a mandatory opportunity field is missing, Sales gets a task, and
// answers it by correcting the fields or overriding with a reason (MPL-1061_Test_Cases.xlsx on
// MPL-1203). Tag convention as in wf-runner-step1.spec.ts: "[MPL1061-TC-nn]" in a title.
//
// How a field is "missing": the runner's mandatory fields are legal_name, address,
// primary_contact_email, specialty and location_count (fact mandatory_fields_present), and a field
// is missing when its KEY is not in the event's values. An empty string counts as present. The cases
// are made in the Workflow Test Console by deleting keys from its "Values (JSON)" box; the task is
// answered in the console's own task card (role bd.sales_ae), because Sales' screens do not show it.
//
// WRITES to the target: each run starts FOUR onboardings ("Test Demo QA <n>"). Serial, no retries.
// Run it with --workers=1: the second describe block (TC-026, TC-022) is not serial, and two admin
// sign-ins at the same time clash (the second lands on /login).
//   case 1: specialty missing        -> TC-019 (held, one task), 030 and 031 (override without a reason),
//                                       028 (override with a reason moves the case on)
//   case 2: three fields missing     -> TC-020 (one task), 029 (a script as the reason is accepted as text)
//   case 3: specialty missing        -> TC-026 (Fields corrected)
//   case 4: specialty only spaces    -> TC-022 (expected: held; the engine counts only an absent key as missing)
//
// Partly covered, by design: the console's task card does not name the missing field, and the reason
// is checked by the console before it is sent. What Sales sees in her own screens is not read here.
// Not here: TC-021, 024 and 027 (they need the Sales screen of the task).

const JIRA = { type: "jira", description: "MPL-1061" };
const TASK = "Mandatory fields are missing: correct them, or override with a reason";
const LOOKUPS = ["npi.lookup", "lexisnexis.lookup", "hibcc.lookup"];

async function startCase(
  wfConsole: WfConsolePage,
  edit: (values: Record<string, unknown>) => void,
): Promise<string> {
  await wfConsole.open();
  const name = await wfConsole.nextFreeCustomerName("Test Demo QA");
  const values = JSON.parse(await wfConsole.valuesJson.inputValue()) as Record<string, unknown>;
  edit(values);
  await wfConsole.valuesJson.fill(JSON.stringify(values, null, 2));
  await wfConsole.fireStart(name);
  await wfConsole.selectWorkflow(name);
  return name;
}

async function lookupsRequested(wfConsole: WfConsolePage): Promise<string[]> {
  return (await wfConsole.outboxRows()).map((r) => r.action).filter((a) => LOOKUPS.includes(a));
}

test.describe("MPL-1061 step 1: a mandatory field is missing (AC6 to AC9)", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 360_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);

  let one = "";
  let three = "";

  test("[MPL1061-TC-19] one mandatory field missing: the case is held and Sales gets one task", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-019, partly: with the key 'specialty' left out, exactly one 'Mandatory fields are missing' task is open " +
        "for bd.sales_ae and no NPI, HIBCC or LexisNexis request is made. That the task NAMES the field is not true on the " +
        "console (its text shows only customer and opportunity): the task text is recorded in the annotations.",
    });
    await signIn({ passwordUser: "admin" });
    one = await startCase(wfConsole, (v) => delete v.specialty);
    test.info().annotations.push({ type: "customer 1", description: one });
    const card = await wfConsole.waitForTask(one, TASK);
    test.info().annotations.push({ type: "task text", description: (await card.innerText()).replace(/\s+/g, " ").slice(0, 300) });
    await expect(wfConsole.page.getByText(TASK, { exact: true })).toHaveCount(1);
    await expect(card).toContainText("Role code: bd.sales_ae");
    expect(await lookupsRequested(wfConsole)).toEqual([]);
  });

  test("[MPL1061-TC-30, 31] overriding without a reason, or with only spaces, is refused and the task stays open", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-030 and 031 (AC9) on the missing-fields task: 'Override with a reason' with an empty reason, then with spaces " +
        "only, is refused ('A reason is required for this answer.'), the task stays open and no lookup starts. The console " +
        "checks the reason before it sends the answer; the server's own check is not reached from here.",
    });
    test.skip(!one, "case 1 was not started");
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(one);
    const card = await wfConsole.waitForTask(one, TASK);
    for (const [label, reason] of [
      ["empty", ""],
      ["spaces only", "    "],
    ] as const) {
      await test.step(`${label}: refused`, async () => {
        const status = await wfConsole.answerTask(card, "Override with a reason", { reason });
        expect(status).toContain("A reason is required");
        await expect(wfConsole.page.getByText(TASK, { exact: true })).toHaveCount(1);
      });
    }
    expect(await lookupsRequested(wfConsole)).toEqual([]);
  });

  test("[MPL1061-TC-28] override with a reason: the task closes and the lookups start", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-028, partly: 'Customer will supply spend after contract' is accepted, the task closes and NPI, HIBCC and " +
        "LexisNexis are requested. That the reason, user and time are in the case history is not shown on the console.",
    });
    test.skip(!one, "case 1 was not started");
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(one);
    const card = await wfConsole.waitForTask(one, TASK);
    const status = await wfConsole.answerTask(card, "Override with a reason", {
      reason: "Customer will supply spend after contract",
    });
    expect(status).toContain("Answered Override with a reason");
    await expect
      .poll(async () => (await lookupsRequested(wfConsole)).sort(), { timeout: 120_000, intervals: [3_000, 5_000, 10_000] })
      .toEqual([...LOOKUPS].sort());
    await wfConsole.selectWorkflow(one);
    await expect(wfConsole.page.getByText(TASK, { exact: true })).toHaveCount(0);
  });

  test("[MPL1061-TC-20] three mandatory fields missing: still ONE task", async ({ signIn, wfConsole }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-020, partly: with 'specialty', 'location_count' and 'address' left out there is exactly one task and no " +
        "lookup. That the one task lists all three fields is not shown on the console.",
    });
    await signIn({ passwordUser: "admin" });
    three = await startCase(wfConsole, (v) => {
      delete v.specialty;
      delete v.location_count;
      delete v.address;
    });
    test.info().annotations.push({ type: "customer 2", description: three });
    await wfConsole.waitForTask(three, TASK);
    await expect(wfConsole.page.getByText(TASK, { exact: true })).toHaveCount(1);
    expect(await lookupsRequested(wfConsole)).toEqual([]);
  });

  test("[MPL1061-TC-29] a script as the override reason is accepted as plain text and nothing runs", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-029, partly: '<script>alert(1)</script>' as the reason is accepted and no browser alert is raised. The 2,000-" +
        "character limit and the way the reason is shown in the case history are not checked.",
    });
    test.skip(!three, "case 2 was not started");
    const dialogs: string[] = [];
    wfConsole.page.on("dialog", (d) => {
      dialogs.push(d.message());
      void d.dismiss();
    });
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(three);
    const card = await wfConsole.waitForTask(three, TASK);
    const status = await wfConsole.answerTask(card, "Override with a reason", { reason: "<script>alert(1)</script>" });
    expect(status).toContain("Answered Override with a reason");
    await wfConsole.page.waitForTimeout(3_000);
    expect(dialogs).toEqual([]);
  });

});

// These two make their own case and need nothing from the ones above, and TC-22 is expected to fail:
// not serial, so neither stops the other.
test.describe("MPL-1061 step 1: a mandatory field is missing, independent cases", () => {
  test.describe.configure({ retries: 0, timeout: 360_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);

  let corrected = "";
  let spaces = "";

  test("[MPL1061-TC-26] Fields corrected: the task closes and the lookups start", async ({ signIn, wfConsole }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-026, partly: 'Fields corrected' is answered (any box it asks for is filled); the task should close and the three " +
        "lookups start. Whether the corrected value is saved on the case is not shown on the console.",
    });
    await signIn({ passwordUser: "admin" });
    corrected = await startCase(wfConsole, (v) => delete v.specialty);
    test.info().annotations.push({ type: "customer 3", description: corrected });
    const card = await wfConsole.waitForTask(corrected, TASK);
    // The answer asks for ALL five mandatory fields (boxes "legal name", "address", "primary contact
    // email", "specialty", "location count"); on QA the server refused the location count typed as
    // text ("Wrong type: location_count"), the other four were accepted.
    const status = await wfConsole.answerTask(card, "Fields corrected", {
      fill: (placeholder) => {
        if (/email/i.test(placeholder)) return "contact@example.com";
        if (/location/i.test(placeholder)) return "3";
        if (/address/i.test(placeholder)) return "100 Main St, Austin, TX 78701";
        if (/legal/i.test(placeholder)) return "Test Demo QA corrected";
        return "ophthalmology";
      },
    });
    test.info().annotations.push({ type: "answer status", description: status });
    expect(status).toContain("Answered Fields corrected");
    await expect
      .poll(async () => (await lookupsRequested(wfConsole)).sort(), { timeout: 120_000, intervals: [3_000, 5_000, 10_000] })
      .toEqual([...LOOKUPS].sort());
  });

  test("[MPL1061-TC-22] a field holding only spaces counts as missing", async ({ signIn, wfConsole }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1061-022: 'specialty' set to three spaces. Expected: the case is held and the task is raised. The runner's rule " +
        "('value_present') only tests for an absent value, so this is expected to FAIL on today's build (a finding, not a " +
        "script error): on QA an empty string already went straight to the lookups.",
    });
    await signIn({ passwordUser: "admin" });
    spaces = await startCase(wfConsole, (v) => (v.specialty = "   "));
    test.info().annotations.push({ type: "customer 4", description: spaces });
    await wfConsole.waitForTask(spaces, TASK, 90_000);
    expect(await lookupsRequested(wfConsole)).toEqual([]);
  });
});
