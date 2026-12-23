import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import type { WfConsolePage } from "../../support/pages/wf-console-page";
import { SKIP_NO_WORKFLOW_RUNNER, urls, workflowRunnerAvailable } from "../../support/test-data";

// MPL-1078 (BE : MKX-01 : 01) Step 1 data agreement: store what the screens send, read it back through the case view.
// Test cases of MPL-1078_Test_Cases.xlsx: TC-1078-002 (a value written is returned), 003/004 (system results returned),
// 006 (the same event twice counts once), 008 (waiting on the customer), 012 and 013 (invalid values refused).
//
// How the case view is read: GET {staff web}/workflow/cases/{id}/view as the signed-in staff member. The Team Lead and the
// admin get mode "full": a header with customer_name, case_id, status and opportunity, and NO data fields (the data fields
// come from a department template). So the tests below say what the view returns and RECORD what it lacks; they do not
// claim a pass for a value the view does not show.
//
// NOT done: TC-001 (mapping not shared, G01), 005 (Release is a person's action), 007 (no agreed time, G02), 009/010
// (no customer sign-in that owns a case), 011 (no department users).
// WRITES to the target: ONE onboarding ("Test Demo QA <n>") that is held and resumed, never released or cancelled.
//
//   E2E_ENV=dev npx playwright test wf-runner-data-agreement --workers=1 --retries=0

const JIRA = { type: "jira", description: "MPL-1078" };
const PREFIX = process.env.E2E_CASE_PREFIX?.trim() || "Test Demo QA";
const EDITED = "salesforce.opportunity.edited";

test.describe("MPL-1078: Step 1 data agreement, read through the case view", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 240_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);

  let customer = "";
  const origin = () => new URL(urls.staffWeb).origin;

  async function readView(wfConsole: WfConsolePage) {
    const id = await wfConsole.onboardingId(customer);
    const res = await wfConsole.page.request.get(`${urls.staffWeb}/workflow/cases/${id}/view`, { headers: { Origin: origin() } });
    let body: { mode?: string; header?: Record<string, unknown>; fields?: Array<{ key: string; value: unknown }> } = {};
    try {
      body = (await res.json()) as typeof body;
    } catch {
      /* not JSON */
    }
    return { http: res.status(), mode: body.mode ?? "", header: body.header ?? {}, fields: body.fields ?? [] };
  }

  const note = (description: string) => test.info().annotations.push({ type: "finding", description });

  test("[MPL1078-setup] admin starts a case and reads its view", async ({ signIn, wfConsole }) => {
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    customer = await wfConsole.nextFreeCustomerName(PREFIX);
    test.info().annotations.push({ type: "customer", description: customer });
    await wfConsole.fireStart(customer);
    await wfConsole.expectWorkflowListed(customer);
    const v = await readView(wfConsole);
    expect(v.http).toBe(200);
    expect(v.mode).toBe("full");
    expect(Object.keys(v.header)).toEqual(expect.arrayContaining(["customer_name", "case_id", "status"]));
    expect(v.header.status).toBe("active");
    note(`view header keys: ${Object.keys(v.header).join(", ")}; data fields: ${v.fields.length}`);
  });

  test("[MPL1078-TC-002] a value written through the event door is returned by the case view (RECORDED)", async ({ signIn, wfConsole }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const res = await wfConsole.postEvent(customer, EDITED, { extra: { values: { specialty: "retina" } } });
    expect(res.status).toBe("accepted");
    const v = await readView(wfConsole);
    const shown = v.fields.find((f) => f.key === "specialty") ?? null;
    const inHeader = Object.prototype.hasOwnProperty.call(v.header, "specialty");
    note(`TC-002: the value was accepted; the view returns it as a field: ${shown ? "yes" : "NO"}; in the header: ${inHeader ? "yes" : "NO"}`);
    // the expectation of the story is that the value is returned; it is recorded, the result goes in the report
    test.info().annotations.push({ type: "expected", description: "AC2: the value is returned by the case read view" });
  });

  test("[MPL1078-TC-003-004] system-produced results (missing fields, Not enriched, HIN, task result, override reason, released) in the view (RECORDED)", async ({
    signIn,
    wfConsole,
  }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const v = await readView(wfConsole);
    const keys = Object.keys(v.header);
    const wanted = ["missing_fields", "not_enriched", "hin", "task_result", "override_reason", "released"];
    const found = wanted.filter((w) => keys.some((k) => k.toLowerCase().includes(w.replace("_", ""))|| k.toLowerCase().includes(w)));
    note(`TC-003/004: header keys ${keys.join(", ")}; of the six AC3 results the header shows: ${found.length ? found.join(", ") : "none"}`);
  });

  test("[MPL1078-TC-006] the same event twice counts once, and the view is unchanged", async ({ signIn, wfConsole }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const key = `mpl1078-dup-${Date.now()}`;
    const first = await wfConsole.postEvent(customer, EDITED, { dedupeKey: key, extra: { values: { specialty: "cornea" } } });
    const again = await wfConsole.postEvent(customer, EDITED, { dedupeKey: key, extra: { values: { specialty: "cornea" } } });
    expect(first.status).toBe("accepted");
    expect(again.status).toBe("duplicate");
    const v = await readView(wfConsole);
    expect(v.header.status).toBe("active");
    note("TC-006 covers the event door only: a screen Release is a person's action and was not submitted");
  });

  test("[MPL1078-TC-008] waiting on the customer: the view shows the state (and a waiting time?)", async ({ signIn, wfConsole }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const held = await wfConsole.postEvent(customer, "command_center.onboarding.held", {
      extra: { actor: "mpl-qa", reason: "awaiting_customer" },
    });
    expect(held.status).toBe("accepted");
    const v = await readView(wfConsole);
    expect(v.header.status).toBe("on_hold");
    const keys = Object.keys(v.header);
    const waiting = keys.filter((k) => /wait|since|reason|hold/i.test(k));
    note(`TC-008: status on_hold is returned; waiting time / reason in the header: ${waiting.length ? waiting.join(", ") : "NONE"}`);
    const resumed = await wfConsole.postEvent(customer, "command_center.onboarding.resumed", { extra: { actor: "mpl-qa" } });
    expect(resumed.status).toBe("accepted");
    await expect.poll(async () => (await readView(wfConsole)).header.status, { timeout: 60_000, intervals: [2_000, 5_000] }).toBe("active");
  });

  test("[MPL1078-TC-012] an invalid email sent straight to the API is refused", async ({ signIn, wfConsole }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const res = await wfConsole.postEvent(customer, EDITED, { extra: { values: { primary_contact_email: "abc" } } });
    test.info().annotations.push({ type: "event door answer", description: `${res.http} ${res.status} ${res.detail}`.trim() });
    expect(res.http, "no server error").toBeLessThan(500);
    expect(res.status, "the value 'abc' must not be accepted as an email").not.toBe("accepted");
    // a refusal because the KEY is not allowed through this door is not a check of the email rule
    if (res.detail === "values_not_allowed") {
      note("TC-012: refused only because primary_contact_email is not a key this door takes (values_not_allowed); the email format rule was NOT exercised. The action API (POST /onboarding/{id}/action) needs a customer session");
    }
  });

  test("[MPL1078-TC-013] an over-long name sent straight to the API is refused", async ({ signIn, wfConsole }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const res = await wfConsole.postEvent(customer, EDITED, { extra: { values: { legal_name: "A".repeat(600) } } });
    test.info().annotations.push({ type: "event door answer", description: `${res.http} ${res.status} ${res.detail}`.trim() });
    expect(res.http, "no server error").toBeLessThan(500);
    expect(res.status, "a 600-character name must not be accepted").not.toBe("accepted");
  });
});
