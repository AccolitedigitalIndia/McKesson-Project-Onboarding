import { mkdirSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import { aliasEnabled, checkBeforeFirstInvite, newInbox } from "../../support/mailbox";
import { SKIP_NO_WORKFLOW_RUNNER, environment, workflowRunnerAvailable } from "../../support/test-data";

// PREPARES a case for wf-runner-step2-invitation.spec.ts (MPL-1088): starts a new onboarding in the Workflow
// Test Console, answers the LexisNexis and HIBCC lookups, and leaves it at the Sales review.
//
// Contact email: with E2E_MAIL_BASE set the case is started with a fresh TEST ALIAS of that address
// (support/mailbox.ts newInbox), so the invitation that dev really sends lands in the test mailbox and can
// be read; without it the console's own generated address is used (contact@<initials>.accolite.com).
//
// It NEVER releases the case. Release is a person's action: do it by hand (Sales review, "Release to the
// customer"), then run wf-runner-step2-invitation.spec.ts. The case is written to .auth/mpl1088-case.json
// (git-ignored), which that spec reads.
//
// WRITES to the target: ONE onboarding ("<prefix> <n>"). On dev, releasing it sends a REAL invitation e-mail.
//
//   E2E_ENV=dev npx playwright test wf-runner-step2-prepare --workers=1

export const CASE_FILE = ".auth/mpl1088-case.json";
const PREFIX = process.env.E2E_CASE_PREFIX?.trim() || "Test Demo QA";

test.describe("MPL-1088 set-up: start a case and take it to the Sales review", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 240_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);

  test("[MPL1088-prepare] start a case (test alias as the contact) and answer the lookups", async ({ signIn, wfConsole }) => {
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    const customer = await wfConsole.nextFreeCustomerName(PREFIX);
    const inbox = aliasEnabled ? newInbox("mpl1088") : null;
    if (inbox) await checkBeforeFirstInvite(inbox.email);
    await wfConsole.fireStart(customer, inbox ? { contactEmail: inbox.email } : {});
    await wfConsole.selectWorkflow(customer);
    await wfConsole.answerLookup("LexisNexis", "Found");
    await wfConsole.answerLookup("HIBCC", "Found", "HIN1234");

    const startedAt = new Date().toISOString();
    mkdirSync(dirname(CASE_FILE), { recursive: true });
    writeFileSync(CASE_FILE, JSON.stringify({ customer, env: environment.name, tag: inbox?.tag ?? null, email: inbox?.email ?? null, startedAt }, null, 2));
    test.info().annotations.push(
      { type: "customer", description: customer },
      { type: "contact", description: inbox ? "a test alias (the address is in .auth/mpl1088-case.json)" : "the generated address (no test mailbox: E2E_MAIL_BASE is not set)" },
      { type: "next", description: `RELEASE "${customer}" by hand on ${environment.name}, then run wf-runner-step2-invitation` },
    );
    console.log(`Case "${customer}" is at the Sales review on ${environment.name}. Release it by hand, then run wf-runner-step2-invitation.`);
  });
});
