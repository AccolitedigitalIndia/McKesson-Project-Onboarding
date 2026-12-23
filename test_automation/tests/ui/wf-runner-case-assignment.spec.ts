import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, signInWithPassword, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import { StaffQueuePage } from "../../support/pages/staff-queue-page";
import { SKIP_NO_WORKFLOW_RUNNER, workflowRunnerAvailable } from "../../support/test-data";

// Workflow runner, end to end through the staff app:
//   admin starts an onboarding in the Workflow Test Console (new, unique customer name)
//   -> the Onboarding Team Lead sees the case unassigned and assigns it to the Onboarding Specialist
//   -> the specialist finds it in My Queue.
//
// Staff sign in with the TEMPORARY password bypass (support/auth/password.ts). The emails and the
// password come from .env; the specialist's display name is read from their own dashboard.
//
// WRITES to the target: each run starts one new onboarding ("Test Demo QA <n>", the next free
// number) and assigns it. Serial with no retries: the later tests use the case the first one made,
// and a retry would start a second onboarding.

const CUSTOMER_PREFIX = "Test Demo QA";

test.describe("workflow runner: start an onboarding, assign it, the specialist gets it", () => {
  // A deployed target: sign-ins and the workflow writing the case take tens of seconds.
  test.describe.configure({ mode: "serial", retries: 0, timeout: 240_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);

  let customer = "";
  let specialistName = "";

  test.beforeAll(async ({ browser }) => {
    // Who the case will be assigned to, as the staff app names them (checks the account works too).
    test.setTimeout(120_000); // the group's timeout does not cover this hook
    const page = await browser.newPage();
    try {
      await signInWithPassword(page, "specialist");
      const queue = new StaffQueuePage(page);
      await queue.open("onboarding-specialist");
      specialistName = await queue.signedInName();
    } finally {
      await page.close();
    }
  });

  test("[MPL1061-TC-01] admin starts an onboarding for a new customer name in the Workflow Test Console", async ({
    signIn,
    wfConsole,
  }) => {
    test.info().annotations.push(
      { type: "jira", description: "MPL-1061" },
      {
        type: "description",
        description:
          "TC-1061-001 (AC1), partly: the start event (E01) creates an onboarding case that the Workflows picker lists. " +
          "That the customer and ONE primary user are linked to it is not checked here (see wf-runner-step1.spec.ts).",
      },
    );
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();

    await test.step("pick the next unused customer name", async () => {
      customer = await wfConsole.nextFreeCustomerName(CUSTOMER_PREFIX);
    });
    test.info().annotations.push({ type: "customer", description: customer });

    await test.step(`fire the start event for "${customer}"`, async () => {
      await wfConsole.fireStart(customer);
    });

    await test.step("the new onboarding is listed in Workflows", async () => {
      await wfConsole.expectWorkflowListed(customer);
    });
  });

  test("the console refuses a customer name that already exists (case and spaces ignored)", async ({
    signIn,
    wfConsole,
  }) => {
    test.skip(!customer, "no onboarding was started");
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.openStartTab();

    for (const name of [customer, `  ${customer.toLowerCase()}  `]) {
      await test.step(`"${name}" is refused`, async () => {
        expect(await wfConsole.enterCustomerName(name)).toBe("taken");
        await expect(wfConsole.customerName).toHaveAttribute("aria-invalid", "true");
        await expect(wfConsole.fireStartButton).toBeDisabled();
      });
    }
  });

  test("the Onboarding Team Lead sees the new case unassigned and assigns it to the specialist", async ({
    signIn,
    staffQueue,
  }) => {
    test.skip(!customer, "no onboarding was started");
    test.info().annotations.push({ type: "customer", description: customer });
    await signIn({ passwordUser: "teamlead" });

    await test.step("the case is in the team's queue, waiting for an owner", async () => {
      await staffQueue.findCase("onboarding-team-lead", customer);
      await expect(staffQueue.assignButton(customer)).toBeVisible();
      await expect(staffQueue.nextStep(customer, "Assign an owner")).toBeVisible();
    });

    await test.step(`assign it to ${specialistName}`, async () => {
      await staffQueue.assignOwner(customer, specialistName);
    });

    await test.step("the Owner column shows the specialist", async () => {
      await expect(staffQueue.caseRow(customer)).toContainText(specialistName);
      await expect(staffQueue.changeOwnerButton(customer, specialistName)).toBeVisible();
      await expect(staffQueue.assignButton(customer)).toBeHidden();
      await expect(staffQueue.nextStep(customer, "No action needed")).toBeVisible();
    });

    await test.step("the assignment is kept after a reload", async () => {
      await staffQueue.findCase("onboarding-team-lead", customer, 30_000);
      await expect(staffQueue.changeOwnerButton(customer, specialistName)).toBeVisible();
    });
  });

  test("the Onboarding Specialist finds the assigned case in My Queue", async ({ signIn, staffQueue }) => {
    test.skip(!customer, "no onboarding was started");
    await signIn({ passwordUser: "specialist" });

    test.info().annotations.push({ type: "customer", description: customer });

    await test.step("the case is in My Queue", async () => {
      await staffQueue.findCase("onboarding-specialist", customer, 30_000);
      await staffQueue.expectQueue("My Queue"); // a selected tab on QA, a section of the page on dev
    });

    await test.step("the case is theirs: the next step is to continue onboarding, and they cannot reassign it", async () => {
      // This queue has no Owner column: a case in "My Queue" is the signed-in specialist's own, and only
      // the Team Lead has the assign / change owner buttons (the Team Lead step reads the owner's name).
      await expect(staffQueue.nextStep(customer, "Continue onboarding")).toBeVisible();
      await expect(staffQueue.assignButton(customer)).toBeHidden();
      await expect(staffQueue.changeOwnerButton(customer, specialistName)).toBeHidden();
    });
  });
});
