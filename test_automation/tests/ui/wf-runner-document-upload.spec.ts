import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import { SKIP_NO_WORKFLOW_RUNNER, urls, workflowRunnerAvailable } from "../../support/test-data";

// MPL-1086 (BE : MK2-03 : 02) Step 2 settings: intake and document upload settings.
// Test cases of MPL-1086_Test_Cases.xlsx: TC-1086-007 (infected file flagged), TC-1086-008 (clean file passes) and
// TC-1086-009 (a non-admin cannot change settings).
//
// The upload is the STAFF route POST /wfr/documents/upload (JSON: onboarding_id, document_type, file_name). It is a MOCK: no
// file is sent or stored, and the "scan" is decided from the file NAME ("virus" or "infected" in the name gives infected).
// The customer route POST {customer api}/documents/upload (multipart) needs a customer sign-in we do not have: it is for Postman.
// WRITES to the target: ONE onboarding ("Test Demo QA <n>") that is never released or cancelled, and a few mock upload events.
//
//   E2E_ENV=dev npx playwright test wf-runner-document-upload --workers=1 --retries=0

const JIRA = { type: "jira", description: "MPL-1086" };
const PREFIX = process.env.E2E_CASE_PREFIX?.trim() || "Test Demo QA";
const origin = () => new URL(urls.staffWeb).origin;
const NO_SUCH = "00000000-0000-4000-8000-000000001086";

test.describe("MPL-1086: document upload (mock) and the settings gate", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 240_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);

  let customer = "";
  const note = (description: string) => test.info().annotations.push({ type: "finding", description });

  async function upload(wfConsole: import("../../support/pages/wf-console-page").WfConsolePage, fileName: string, documentType = "w_9") {
    const res = await wfConsole.page.request.post(`${urls.staffWeb}/wfr/documents/upload`, {
      headers: { Origin: origin() },
      data: { onboarding_id: await wfConsole.onboardingId(customer), document_type: documentType, file_name: fileName },
    });
    let body: { scan?: string; version_no?: number; requests_completed?: number; error?: { code?: string } } = {};
    try {
      body = (await res.json()) as typeof body;
    } catch {
      /* not JSON */
    }
    return { http: res.status(), scan: body.scan ?? "", version: body.version_no ?? 0, code: body.error?.code ?? "" };
  }

  test("[MPL1086-setup] admin starts a case", async ({ signIn, wfConsole }) => {
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    customer = await wfConsole.nextFreeCustomerName(PREFIX);
    test.info().annotations.push({ type: "customer", description: customer });
    await wfConsole.fireStart(customer);
    await wfConsole.expectWorkflowListed(customer);
  });

  test("[MPL1086-TC-008] a clean file passes the (mock) scan", async ({ signIn, wfConsole }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const r = await upload(wfConsole, "mpl1086_w9_clean.pdf");
    test.info().annotations.push({ type: "answer", description: `${r.http} scan=${r.scan} version=${r.version} ${r.code}`.trim() });
    if (r.http === 422) note(`TC-008: the document type w_9 is not known on this environment (${r.code})`);
    expect(r.http).toBe(201);
    expect(r.scan).toBe("clean");
    note("TC-008: mock only: the file itself is not sent or stored; the scan result comes from the file name");
  });

  test("[MPL1086-TC-007] an infected file is flagged by the (mock) scan", async ({ signIn, wfConsole }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const r = await upload(wfConsole, "mpl1086_w9_infected.pdf");
    test.info().annotations.push({ type: "answer", description: `${r.http} scan=${r.scan} version=${r.version} ${r.code}`.trim() });
    expect(r.http).toBe(201);
    expect(r.scan).toBe("infected");
    note("TC-007: the 'scan' only looks at the NAME (virus or infected). A real EICAR file is not scanned; and the response says nothing about 'not stored' or a message to the customer");
  });

  test("[MPL1086-TC-006] file type on the staff upload route: record what happens for an .exe name and an unknown document type", async ({
    signIn,
    wfConsole,
  }) => {
    test.skip(!customer, "no case was started");
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const exe = await upload(wfConsole, "mpl1086_tool.exe");
    test.info().annotations.push({ type: "answer exe", description: `${exe.http} scan=${exe.scan} ${exe.code}`.trim() });
    note(`TC-006 (staff route only): a file name ending .exe was ${exe.http === 201 ? "ACCEPTED (no file type check on this route)" : `refused (${exe.http} ${exe.code})`}. The customer route's type check (415) needs a customer sign-in: run it in Postman`);
    const bad = await upload(wfConsole, "mpl1086_w9.pdf", "no_such_document_type");
    test.info().annotations.push({ type: "answer bad type", description: `${bad.http} ${bad.code}`.trim() });
    expect(bad.http).toBe(422);
    expect(bad.code).toBe("unknown_document_type");
  });

  test("[MPL1086-TC-009] a specialist (non-admin) cannot read or change the settings", async ({ signIn, page }) => {
    test.info().annotations.push(JIRA);
    await signIn({ passwordUser: "specialist" });
    await page.goto(`${urls.staffWeb}/`);
    const h = { Origin: origin() };
    const read = await page.request.get(`${urls.staffWeb}/wfr/configurator/step2-settings`, { headers: h });
    // a write aimed at an id that matches nothing: refused for permission, or 404 if it were allowed; never stored
    const write = await page.request.patch(`${urls.staffWeb}/wfr/configurator/steps/${NO_SUCH}`, { headers: h, data: {} });
    test.info().annotations.push({ type: "answers", description: `read ${read.status()}, write ${write.status()}` });
    note("TC-009: no intake-settings route exists; this checks the general settings routes (step2-settings, steps)");
    expect(read.status()).toBe(403);
    expect(write.status()).toBe(403);
  });
});
