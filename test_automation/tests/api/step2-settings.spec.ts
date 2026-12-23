import type { Page } from "@playwright/test";
import { expect, test } from "../../support/fixtures";
import { passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN } from "../../support/auth";
import { SKIP_NO_WORKFLOW_RUNNER, urls, workflowRunnerAvailable } from "../../support/test-data";

// MPL-1085 "BE : MK2-03 : 01 : Step 2 settings: read, save and update the invitation settings"
// (MPL-1085_Test_Cases.xlsx on MPL-1227, TC-1085-001..011). Tag convention: "[MPL1085-TC-nn]" in a title.
//
// The calls go through the staff BFF's Workflow Runner proxy, as the console does:
//   GET|PUT  <staff host>/wfr/configurator/step2-settings[/history|/timers|/link-lifetime|/sender]
// signed in as the admin (the proxy needs roles.manage or wf_runner.access, and configurator.access).
// A write also needs the Origin header a browser sends (the BFF refuses a write without it: 403
// "Origin not allowed"), which Playwright's request client does not add by itself.
//
// WRITES NOTHING: every PUT here carries a value the service refuses BEFORE it saves (422
// step2_setting_not_valid), and each test checks that the settings and the history are unchanged.
//
// Covered: TC-001 (read), TC-003 and TC-004 (values refused together: reach-out later than, or equal
// to, the lock-out time or the link lifetime), TC-007 (zero, negative or text refused), TC-008 (sender
// read; the default sender, because setting one is a write).
// Not here: TC-002 (a save and a restore, writes shared config), TC-005 (the link lifetime is Okta's:
// the saved value only checks the timers), TC-009 and TC-010 (a real Okta invitation and mailbox),
// TC-006 (needs a published draft and a running case), TC-011 (needs a user without
// configurator.access: on QA the four test users all hold it, only the department team leads do not).

const JIRA = { type: "jira", description: "MPL-1085" };
const SETTINGS = "step2-settings";
const DEFAULT_SENDER = "Okta (the organisation's default sender)";

type Settings = {
  workflow_key: string;
  current: { version_no: number; reach_out_after: string; lock_out_after: string } | null;
  draft: unknown;
  link_lifetime_hours: number;
  link_lifetime_is_default: boolean;
  sender: string;
  sender_is_default: boolean;
};
type Refusal = { error: { code: string; message: string; reference: string } };

async function read(page: Page, path = SETTINGS): Promise<{ status: number; body: unknown }> {
  const res = await page.request.get(`${urls.staffWeb}/wfr/configurator/${path}`);
  return { status: res.status(), body: await res.json() };
}

async function put(page: Page, path: string, data: Record<string, unknown>): Promise<{ status: number; body: Refusal }> {
  const res = await page.request.put(`${urls.staffWeb}/wfr/configurator/${SETTINGS}/${path}`, {
    data,
    headers: { Origin: new URL(urls.staffWeb).origin },
  });
  return { status: res.status(), body: (await res.json()) as Refusal };
}

/** The settings and the history: what a refused call must leave exactly as it was. */
async function snapshot(page: Page): Promise<string> {
  const [settings, history] = await Promise.all([read(page), read(page, `${SETTINGS}/history`)]);
  expect(settings.status).toBe(200);
  expect(history.status).toBe(200);
  return JSON.stringify({ settings: settings.body, history: history.body });
}

async function expectRefused(
  page: Page,
  path: string,
  data: Record<string, unknown>,
  reason: RegExp,
): Promise<void> {
  const res = await put(page, path, data);
  expect(res.status, JSON.stringify(data)).toBe(422);
  expect(res.body.error.code).toBe("step2_setting_not_valid");
  expect(res.body.error.message).toMatch(reason);
  expect(res.body.error.reference).toBeTruthy();
}

test.describe("MPL-1085 step 2 settings (read, and values the service refuses)", () => {
  test.describe.configure({ mode: "serial", retries: 0, timeout: 120_000 });
  test.skip(!passwordLoginEnabled, SKIP_NO_PASSWORD_LOGIN);
  test.skip(!workflowRunnerAvailable, SKIP_NO_WORKFLOW_RUNNER);

  test.beforeEach(async ({ signIn, page }) => {
    await page.context().clearCookies(); // a kept session is added to the jar, never replaces it
    await signIn({ passwordUser: "admin" });
  });

  test("[MPL1085-TC-01] reading the settings returns the current values", async ({ page }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1085-001. Partly checked: the read returns the live timers, the link lifetime (a whole number of hours, " +
        "the 72 hour default until one is saved) and the sender. The case's own precondition (a lifetime of 72 hours " +
        "SET by someone) is not made, because that is a write.",
    });
    const { status, body } = await read(page);
    expect(status).toBe(200);
    const s = body as Settings;
    expect(s.workflow_key).toBe("onboarding_v2");
    expect(s.current?.reach_out_after).toMatch(/\S/);
    expect(s.current?.lock_out_after).toMatch(/\S/);
    expect(Number.isInteger(s.link_lifetime_hours)).toBe(true);
    expect(s.link_lifetime_hours).toBeGreaterThan(0);
    if (s.link_lifetime_is_default) expect(s.link_lifetime_hours).toBe(72);
  });

  test("[MPL1085-TC-08] the sender setting shows the sender", async ({ page }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1085-008. Partly checked: the read shows a sender label, the default one when nobody saved a sender. " +
        "Saving a sender and reading it back is a write and is not done here.",
    });
    const s = (await read(page)).body as Settings;
    expect(s.sender).toMatch(/\S/);
    if (s.sender_is_default) expect(s.sender).toBe(DEFAULT_SENDER);
  });

  test("[MPL1085-TC-03] reach-out later than the lock-out time or the link lifetime is refused, nothing saved", async ({
    page,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1085-003 (AC3). The case says reach-out 80 hours against an expiry of 72 hours. The service has two limits: " +
        "the lock-out time (72 hours) and the link lifetime (72 hours). Both are tried, with the reason checked.",
    });
    const before = await snapshot(page);
    await expectRefused(page, "timers", { reach_out_after: "80 hours", lock_out_after: "72 hours" }, /earlier than the lock-out/i);
    // A link lifetime shorter than the live reach-out time (48 hours): the link would already have expired.
    await expectRefused(page, "link-lifetime", { value: "1", reason: "QA check: invalid value" }, /earlier than the link lifetime/i);
    expect(await snapshot(page)).toBe(before);
  });

  test("[MPL1085-TC-04] reach-out equal to the lock-out time or the link lifetime is refused (G01), nothing saved", async ({
    page,
  }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1085-004 (AC3 edge, gap G01). The workbook leaves open whether an equal value is allowed. The service refuses it " +
        "(it asks for 'earlier than'). Recorded here as the behaviour; the gap stays open until the story says so.",
    });
    const before = await snapshot(page);
    const hours = ((await read(page)).body as Settings).link_lifetime_hours;
    await expectRefused(page, "timers", { reach_out_after: "72 hours", lock_out_after: "72 hours" }, /earlier than the lock-out/i);
    await expectRefused(
      page,
      "timers",
      { reach_out_after: `${hours} hours`, lock_out_after: `${hours * 2} hours` },
      /earlier than the link lifetime/i,
    );
    expect(await snapshot(page)).toBe(before);
  });

  test("[MPL1085-TC-07] zero, negative or text timer values are refused, nothing saved", async ({ page }) => {
    test.info().annotations.push(JIRA, {
      type: "description",
      description:
        "TC-1085-007 (AC5): 0 hours, -5 hours and text for a timer, and 0, -5 and text for the link lifetime. " +
        "Each answers 422 step2_setting_not_valid with a reason; the settings and the history stay as they were.",
    });
    const before = await snapshot(page);
    for (const bad of ["0 hours", "-5 hours", "abc"]) {
      await expectRefused(page, "timers", { reach_out_after: bad, lock_out_after: "72 hours" }, /reach-out time/i);
    }
    for (const bad of ["0", "-5", "abc"]) {
      await expectRefused(page, "link-lifetime", { value: bad, reason: "QA check: invalid value" }, /link lifetime/i);
    }
    expect(await snapshot(page)).toBe(before);
  });
});
