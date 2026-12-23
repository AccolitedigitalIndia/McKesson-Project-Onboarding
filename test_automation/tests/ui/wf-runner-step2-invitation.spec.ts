import { existsSync, readFileSync } from "node:fs";
import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import { mailboxEnabled, waitForEmail, type MailInbox } from "../../support/mailbox";
import { SKIP_NO_WORKFLOW_RUNNER, environment, urls, workflowRunnerAvailable } from "../../support/test-data";

// MPL-1088 (BE: Step 2 workflow: invite the customer, wait, remind and handle expiry until sign-in),
// through the Workflow Test Console of the staff app, on DEV and on QA (E2E_ENV=dev | testing).
//
// The case has to be RELEASED already (Step 1 done, the Sales review answered by a person): this spec
// never submits Release or Cancel. Take it from wf-runner-step2-prepare.spec.ts (which writes
// .auth/mpl1088-case.json, with a test alias as the contact when E2E_MAIL_BASE is set) or name any released
// case in E2E_MPL1088_CASE (e.g. "Test Demo QA 19"). The spec runs the case through Step 2 in order, so it
// is SERIAL and uses the case up (the sign-in at the end closes Step 2): a new released case is needed for
// the next run.
//
//   E2E_ENV=dev npx playwright test wf-runner-step2-invitation --workers=1
//
// DEV is the reference (it has the latest code and the real invitation service: INVITATION_AUTO_APPROVE, Okta
// e-mails the contact). QA follows when its build arrives. The spec tells the two apart by what the case shows:
//   * an open task "Invitation: send the sign-in invitation to the primary contact" = the SIMULATED invitation
//     (WORKER_ADAPTERS=manual, no invitation service, no e-mail): the spec approves it, and mocks
//     okta.invitation.sent after a resend (the simulation does not raise it again);
//   * no such task = the REAL invitation service: nothing is approved or mocked for the invitation; with a
//     readable test mailbox (E2E_MAIL_BASE + Graph) the e-mails are checked too (one invitation, one resend).
// A failed send on dev (the task "The invitation call failed: retry it, or terminate the case") is recorded by
// TC-003 and the cases after it stop, since no clocks start.
// The clock is the console's "+N days" (whole days: +2 = 48 hours, +3 = 72 hours), so 47:59 (TC-008) is
// checked as "one day in".
//
// MOCKED, on both: the Okta bounce (TC-006b), sent to POST /wfr/events as Okta would (wfConsole.sendEvent).
// It tests how the WORKFLOW reacts, not Okta's hook or the BFF that finds the person by address.

const SAVED = existsSync(".auth/mpl1088-case.json")
  ? (JSON.parse(readFileSync(".auth/mpl1088-case.json", "utf8")) as {
      customer: string;
      env: string;
      tag: string | null;
      email: string | null;
      startedAt: string;
    })
  : null;
const CASE = process.env.E2E_MPL1088_CASE?.trim() || (SAVED?.env === environment.name ? SAVED.customer : "");
// The test alias the case was started with, when this case is the saved one.
const INBOX: MailInbox | null = SAVED?.email && SAVED.tag && SAVED.customer === CASE ? { tag: SAVED.tag, email: SAVED.email } : null;
const CAN_READ_MAIL = mailboxEnabled && INBOX !== null;
// Set by the first test: true when the invitation was the simulated task, false for the real service.
let simulatedInvitation: boolean | null = null;
let invitationFailed = false;

const INVITATION_TASK = "Invitation: send the sign-in invitation to the primary contact";
const REACH_OUT_TASK = "48 hours, no sign-in: reach out to the customer";
const LOCKOUT_TASK = "72 hours: the invitation link is locked out. Resend it, or terminate the case";
const REMINDER = "workflow.timer.s02_reminder.due";
const LOCKOUT = "workflow.timer.s02_lockout.due";
const FAILED_TASK = "The invitation call failed: retry it, or terminate the case";
const BOUNCED_TASK = "The invitation bounced: correct the address in Salesforce, then send it again";
const SIGNED_IN = "portal.customer.signed_in";
const BOUNCED = "okta.invitation.bounced";

test.describe("MPL-1088 step 2: invite, wait, remind, expire, sign in", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 240_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);
  test.skip(!CASE, "name a released case in E2E_MPL1088_CASE, or run wf-runner-step2-prepare first and release its case by hand");

  test.beforeEach(async ({ signIn, wfConsole, page }) => {
    test.skip(invitationFailed, "the invitation failed (TC-003): no clocks started, so the cases that follow cannot run");
    test.info().annotations.push({ type: "jira", description: "MPL-1088" }, { type: "customer", description: CASE });
    await page.context().clearCookies();
    await signIn({ passwordUser: "admin" });
    await wfConsole.open();
    await wfConsole.selectWorkflow(CASE);
  });

  test("[MPL1088-TC-003] a failed send gives the Team Lead a task with Retry and Terminate (only when this case's invitation failed)", async ({
    wfConsole,
    page,
  }) => {
    const failed = (await page.getByText(FAILED_TASK, { exact: true }).count()) > 0;
    test.info().annotations.push({ type: "invitation failed", description: String(failed) });
    test.skip(!failed, "this case's invitation did not fail: nothing to check here (a failed send needs the real invitation service to refuse or fail)");
    invitationFailed = true;
    const card = wfConsole.taskCard(FAILED_TASK);
    const answers = card.getByRole("group", { name: "Answers" });
    await expect(answers.getByRole("button", { name: "Retry the invitation", exact: true })).toBeVisible();
    await expect(answers.getByRole("button", { name: "Terminate the case", exact: true })).toBeVisible();
    // AC3: the task carries the cause. Recorded as shown (wording only, no address).
    test.info().annotations.push({ type: "failed task as shown", description: (await card.innerText()).replace(/\s+/g, " ").slice(0, 300) });
  });

  test("[MPL1088-TC-006] the invitation is approved and three waits start: sign-in, the 48-hour timer, a bounce", async ({
    wfConsole,
    page,
  }) => {
    await test.step("the simulated invitation task is approved when it is still open (once per case)", async () => {
      const open = await page.getByText(INVITATION_TASK, { exact: true }).count();
      simulatedInvitation = open > 0;
      test.info().annotations.push({ type: "invitation", description: simulatedInvitation ? "simulated (a task to approve)" : "real service (no task to approve)" });
      if (open > 0) {
        const answer = await wfConsole.approveTask(INVITATION_TASK);
        test.info().annotations.push({ type: "invitation", description: answer });
        await wfConsole.selectWorkflow(CASE);
      }
    });

    await test.step("the 48-hour and the lock-out timers are scheduled and waiting", async () => {
      await expect(async () => {
        await wfConsole.selectWorkflow(CASE);
        const rows = await wfConsole.scheduledEvents();
        const waiting = (e: string) => rows.some((r) => r.event.endsWith(e) && r.status === "waiting");
        expect(waiting(REMINDER), "reminder timer waiting").toBe(true);
        expect(waiting(LOCKOUT), "lock-out timer waiting").toBe(true);
      }).toPass({ timeout: 90_000, intervals: [3_000, 5_000] });
    });

    await test.step("the real invitation e-mail arrives once (needs the real service and a readable test mailbox)", async () => {
      if (simulatedInvitation || !CAN_READ_MAIL || !SAVED) {
        test.info().annotations.push({ type: "e-mail", description: "not checked: " + (simulatedInvitation ? "the invitation is simulated (no e-mail is sent)" : "no readable test mailbox (E2E_MAIL_BASE, Graph) or no prepared case") });
        return;
      }
      const first = await waitForEmail(INBOX!, { receivedAfter: new Date(SAVED.startedAt), timeoutMs: 180_000 });
      test.info().annotations.push({ type: "e-mail subject", description: first.subject ?? "" });
      // AC1 and AC2: one invitation, and no second one.
      await expect(waitForEmail(INBOX!, { receivedAfter: new Date(first.timestamp + 1_000), timeoutMs: 20_000 })).rejects.toThrow(/No email/);
    });

    await test.step("the run waits for a sign-in (it can be played)", async () => {
      const playable = (await wfConsole.playableEvents()).join(" | ");
      test.info().annotations.push({ type: "playable events", description: playable });
      expect(playable).toContain(SIGNED_IN);
      // A bounce is watched for by the workflow (fact invitation_bounced) but no step is BLOCKED on it, so
      // the console's "Play an event" never offers it: the third wait is recorded, not asserted (TC-006, partly).
      test.info().annotations.push({
        type: "bounce wait",
        description: `${BOUNCED} offered by the console: ${playable.includes(BOUNCED)} (not offered = not verifiable from the console)`,
      });
    });
  });

  test("[MPL1088-TC-008] one day in, the 48-hour task does not exist yet", async ({ wfConsole, page }) => {
    await wfConsole.moveTime(1);
    await page.waitForTimeout(8_000);
    await wfConsole.selectWorkflow(CASE);
    await expect(page.getByText(REACH_OUT_TASK, { exact: true })).toHaveCount(0);
    await expect(page.getByText(LOCKOUT_TASK, { exact: true })).toHaveCount(0);
  });

  test("[MPL1088-TC-007] at 48 hours the contact task appears (and the case stays open)", async ({ wfConsole }) => {
    await wfConsole.moveTime(1); // two days in
    const card = await wfConsole.waitForTask(CASE, REACH_OUT_TASK);
    await expect(card).toBeVisible();
    // The 72-hour task must not exist yet.
    await expect(wfConsole.page.getByText(LOCKOUT_TASK, { exact: true })).toHaveCount(0);
  });

  test("[MPL1088-TC-009] at 72 hours the link is locked out and a Resend or Terminate task appears", async ({ wfConsole }) => {
    await wfConsole.moveTime(1); // three days in
    const card = await wfConsole.waitForTask(CASE, LOCKOUT_TASK);
    const answers = card.getByRole("group", { name: "Answers" });
    await expect(answers.getByRole("button", { name: "Resend the invitation", exact: true })).toBeVisible();
    await expect(answers.getByRole("button", { name: "Terminate the case", exact: true })).toBeVisible();
    const rows = await wfConsole.scheduledEvents();
    test.info().annotations.push({ type: "scheduled events", description: JSON.stringify(rows) });
    expect(rows.find((r) => r.event.endsWith(LOCKOUT))?.status).toMatch(/arrived/);
  });

  test("[MPL1088-TC-010] days later with the task untouched, the case is still open", async ({ wfConsole, page }) => {
    await wfConsole.moveTime(8);
    await page.waitForTimeout(8_000);
    await wfConsole.selectWorkflow(CASE);
    await expect(page.getByText(LOCKOUT_TASK, { exact: true })).toBeVisible();
    await expect(page.getByText(REACH_OUT_TASK, { exact: true })).toBeVisible();
    const state = (await wfConsole.card("Case state").innerText()).replace(/\s+/g, " ");
    test.info().annotations.push({ type: "case state", description: state.slice(0, 300) });
    // The card also holds the console's own "Cancel the case..." button, so the status line is what counts.
    expect(state).toMatch(/Status:\s*active/i);
  });

  test("[MPL1088-TC-011] Resend restarts Step 2 and the 72-hour clock", async ({ wfConsole }) => {
    const before = await wfConsole.scheduledEvents();
    const oldLockout = before.filter((r) => r.event.endsWith(LOCKOUT)).map((r) => r.due);
    const card = wfConsole.taskCard(LOCKOUT_TASK);
    const resendAt = new Date();
    const status = await wfConsole.answerTask(card, "Resend the invitation");
    test.info().annotations.push({ type: "resend", description: status });

    await test.step("Step 2 restarts and the invitation is queued again", async () => {
      await expect(async () => {
        const inbox = await wfConsole.inboxRows();
        const resend = inbox.find((r) => r.event === "command_center.invitation.resend_requested");
        expect(resend?.action, "the resend request restarts the step").toContain("restart_step");
        await wfConsole.selectWorkflow(CASE);
        const outbox = await wfConsole.outboxRows();
        expect(outbox.filter((r) => r.type === "invite_user").length, "invite_user queued again").toBeGreaterThan(1);
      }).toPass({ timeout: 90_000, intervals: [3_000, 5_000] });
    });

    await test.step("the 72-hour clock restarts: a new lock-out timer is waiting", async () => {
      // SIMULATED invitation (QA: WORKER_ADAPTERS=manual): the sender finds the invitation task it made before and does
      // not raise okta.invitation.sent again, so nothing starts the clocks. The real invitation service does (dev).
      // So on the simulation the event is MOCKED (sent to the event door as the service would) and the check is how
      // the WORKFLOW reacts: a new lock-out timer. On the REAL service nothing is mocked: the event must arrive.
      const waitingNew = async () => {
        await wfConsole.selectWorkflow(CASE);
        const rows = await wfConsole.scheduledEvents();
        return rows.filter((r) => r.event.endsWith(LOCKOUT) && r.status === "waiting" && !oldLockout.includes(r.due));
      };
      let fresh: { due: string }[] = [];
      const natural = simulatedInvitation ? 20_000 : 120_000;
      await expect(async () => {
        fresh = await waitingNew();
        expect(fresh.length, "a waiting lock-out timer").toBeGreaterThan(0);
      })
        .toPass({ timeout: natural, intervals: [3_000, 5_000] })
        .catch(() => undefined);
      test.info().annotations.push({ type: "new lock-out timer without a mock", description: String(fresh.length) });
      if (fresh.length === 0) {
        expect(simulatedInvitation, "on the real invitation service a resend must raise okta.invitation.sent by itself: no new timer started").toBe(true);
        const answer = await wfConsole.sendEvent(CASE, "okta.invitation.sent");
        test.info().annotations.push({ type: "MOCK okta.invitation.sent", description: answer });
        expect(answer).toBe("accepted");
        await expect(async () => {
          fresh = await waitingNew();
          expect(fresh.length, "a waiting lock-out timer after the invitation-sent event").toBeGreaterThan(0);
        }).toPass({ timeout: 90_000, intervals: [3_000, 5_000] });
      }
      test.info().annotations.push({ type: "new lock-out timer", description: JSON.stringify(fresh) });
    });

    await test.step("the resend e-mail arrives (real service and a readable test mailbox only)", async () => {
      if (simulatedInvitation || !CAN_READ_MAIL) {
        test.info().annotations.push({ type: "e-mail", description: "not checked (simulated invitation, or no readable test mailbox)" });
        return;
      }
      const mail = await waitForEmail(INBOX!, { receivedAfter: resendAt, timeoutMs: 180_000 });
      test.info().annotations.push({ type: "resend e-mail subject", description: mail.subject ?? "" });
    });
  });

  test("[MPL1088-TC-006b] a bounce (mocked okta.invitation.bounced) gives the Team Lead the 'invitation bounced' task", async ({
    wfConsole,
    page,
  }) => {
    const answer = await wfConsole.sendEvent(CASE, "okta.invitation.bounced");
    test.info().annotations.push({ type: "MOCK okta.invitation.bounced", description: answer });
    expect(answer).toBe("accepted");
    const card = await wfConsole.waitForTask(CASE, BOUNCED_TASK);
    await expect(card.getByRole("group", { name: "Answers" }).getByRole("button", { name: "Address corrected: send the invitation again", exact: true })).toBeVisible();
    // A bounce is a task for the Team Lead: it does not cancel the case or the timers. (The 48-hour task of
    // before is gone because the Resend of TC-011 restarted Step 2: a restart closes that step's tasks.)
    const timers = await wfConsole.scheduledEvents();
    test.info().annotations.push({ type: "timers after the bounce", description: JSON.stringify(timers) });
    expect(timers.filter((r) => r.status === "waiting").length, "a timer is still waiting after the bounce").toBeGreaterThan(0);
    expect(await page.getByText("Status: active").count()).toBeGreaterThan(0);
  });

  test("[MPL1088-TC-012][MPL1088-TC-013] the customer signs in: contact tasks close; the same event again changes nothing", async ({
    wfConsole,
    page,
  }) => {
    let payload = "";
    await test.step("play portal.customer.signed_in", async () => {
      payload = await wfConsole.playEvent(SIGNED_IN);
    });

    await test.step("the 48-hour task is closed", async () => {
      await expect(async () => {
        await wfConsole.selectWorkflow(CASE);
        await expect(page.getByText(REACH_OUT_TASK, { exact: true })).toHaveCount(0, { timeout: 4_000 });
      }).toPass({ timeout: 120_000, intervals: [3_000, 5_000, 10_000] });
    });

    const steps = await test.step("Steps 3 and 4 are started (recorded)", async () => {
      const text = (await wfConsole.card("Steps started").innerText()).replace(/\s+/g, " ");
      test.info().annotations.push({ type: "steps started", description: text.slice(0, 400) });
      return text;
    });
    expect(steps).toMatch(/S3|S4/);

    await test.step("send the SAME payload again (same dedupe key): the runner answers duplicate, the Inbox holds it once", async () => {
      // The console stops offering an event the case already received, so the replay goes to the event
      // door itself (POST /wfr/events through the staff BFF), as the console's payload editor does.
      await wfConsole.selectWorkflow(CASE);
      const before = (await wfConsole.inboxRows()).filter((r) => r.event === SIGNED_IN).length;
      const replay = await page.request.post(`${urls.staffWeb}/wfr/events`, {
        data: JSON.parse(payload),
        headers: { Origin: new URL(urls.staffWeb).origin },
      });
      expect(replay.ok(), "the event door accepts the request").toBe(true);
      const answer = (await replay.json()) as { status?: string };
      test.info().annotations.push({ type: "replay answer", description: String(answer.status) });
      expect(answer.status).toBe("duplicate");
      const after = (await wfConsole.inboxRows()).filter((r) => r.event === SIGNED_IN).length;
      test.info().annotations.push({ type: "sign-in events in the Inbox", description: `${before} before, ${after} after the replay` });
      expect(before).toBe(1);
      expect(after).toBe(before);
    });
  });
});
