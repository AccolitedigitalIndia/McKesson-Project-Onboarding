import { type Page } from "@playwright/test";
import { contrastOnly, axeViolations, seriousNotContrast } from "../../support/axe";
import {
  codeIn,
  createActiveCustomer,
  newPassword,
  signInReal,
  toCodeScreen,
  type RealCustomer,
} from "../../support/customer";
import { expect, test } from "../../support/fixtures";
import { oktaAccountState } from "../../support/invitation";
import { enterCode, enterEmail, enterPassword, sessionStatus } from "../../support/signin";
import {
  authData,
  features,
  invitationSendEnabled,
  SKIP_NO_CUSTOMER_SIGNIN,
  SKIP_NO_INVITATION_SEND,
  SKIP_NO_MOCK_SIGNIN,
  SKIP_NO_SLOW,
  slowEnabled,
  urls,
} from "../../support/test-data";
import {
  newTestmailInbox,
  SKIP_NO_TESTMAIL,
  testmailEnabled,
  waitForEmail,
  type TestmailEmail,
} from "../../support/testmail";

// MPL-349 E5-04 Password reset and account recovery, against real Okta (QA). Test case ids of
// "MPL-349 QA Test Cases" are in brackets.
//
// Under okta_js Okta emails a reset email that holds a link AND a 6-digit code; OnBoard's
// screen asks for the code (/forgot-password/sent), then the new password (/reset-password/new),
// then "Your password has been updated" (/reset-password/done). A reset never signs the customer
// in: the next sign-in asks for the password and the emailed code (the second factor).
//
// One real customer (one Okta user, see support/okta-slots.ts) goes through the cases in order:
// a retry would start another reset, so retries are off. About 20 test emails per run.
//
// Not automated: AC4 and AC5 (the support hand-off and the account recovery table are not
// defined), the passkey recovery (out of scope for Phase 1), Okta Verify as the lost
// authenticator (QA's second factor is the emailed code), Firefox and Safari (Chromium only),
// and the screen reader.

const { staff } = authData;

// The reset request is limited to 5 a minute per client ("Too many attempts. Wait a minute, then
// try again."). Every request this spec makes first waits for room in that window, so one test
// never trips the limit for the next. Only the throttling test asks for the limit on purpose.
const WINDOW_MS = 61_000;
const starts: number[] = [];
async function roomForRequests(count = 1): Promise<void> {
  for (;;) {
    const now = Date.now();
    while (starts.length > 0 && now - starts[0]! > WINDOW_MS) starts.shift();
    if (starts.length + count <= 5) break;
    await new Promise((r) => setTimeout(r, Math.max(starts[0]! + WINDOW_MS - now, 500)));
  }
}
const noteRequest = () => starts.push(Date.now());
// POST /auth/recovery/okta/start answers {"step":"not_found"} and the page shows nothing.
const DEFECT_NOT_FOUND =
  "MPL349-D1: an address with no account gets no message on the forgot-password page (the API says not_found)";
const real = () => features.customerSignin && !features.mockSignin;

test.describe("password recovery: screens that need no account", () => {
  // [TC-13]
  test("[MPL349-TC-13] an invalid email is stopped on the page and nothing is sent", async ({
    page,
  }) => {
    const sent: string[] = [];
    page.on("request", (r) => {
      if (/recovery/i.test(r.url())) sent.push(r.url());
    });
    await page.goto("/forgot-password");
    for (const bad of ["abc", "abc@", "a b@x.com"]) {
      await page.getByLabel("Email address").fill(bad);
      await page.getByRole("button", { name: "Send reset link" }).click();
      await expect(page.getByText("Enter a valid email address."), bad).toBeVisible();
      await expect(page).toHaveURL(/\/forgot-password$/);
    }
    expect(sent).toEqual([]);
  });

  // [TC-15] A reset link with a token Okta never issued (and a cut-off one). Under okta_js Okta's
  // own link is the one in the email, so OnBoard's /reset-password?token= is not used by a
  // customer; whatever opens it must be safe: no password form, no detail, the token hidden.
  for (const [name, token] of [
    ["an unknown token", "qaTamperedResetToken0000000000"],
    ["a truncated token", "q"],
  ] as const) {
    test(`[MPL349-TC-15] ${name} shows a safe screen with no password form, and hides the token`, async ({
      page,
    }) => {
      await page.goto(`/reset-password?token=${token}`);
      await expect(page).toHaveURL(/\/reset-password\/expired$|\/login\/error/, {
        timeout: 30_000,
      });
      await expect(
        page
          .getByRole("heading", { name: "This reset link has expired" })
          .or(page.getByRole("heading", { name: /couldn't sign you in/i })),
      ).toBeVisible();
      await expect(page.getByLabel("New password")).toHaveCount(0);
      await expect(page.getByText(/traceback|stack|exception|undefined/i)).toHaveCount(0);
      expect(page.url()).not.toContain(token);
    });
  }

  // [TC-36] axe-core WCAG 2.1 A/AA on the screens that need no account.
  for (const [name, path] of [
    ["forgot password", "/forgot-password"],
    ["reset link expired", "/reset-password/expired"],
    ["password updated", "/reset-password/done"],
  ] as const) {
    test(`no serious WCAG violations other than contrast: ${name}`, async ({ page }) => {
      await page.goto(path);
      const found = seriousNotContrast(await axeViolations(page));
      expect(found, JSON.stringify(found)).toEqual([]);
    });
  }

  // [TC-36] MPL-347 found footer links at 4.02:1 on the Log In screen (MPL-1019); checked here too.
  test("[MPL349-TC-36] text has enough contrast on the forgot-password screen", async ({
    page,
  }) => {
    await page.goto("/forgot-password");
    const found = contrastOnly(await axeViolations(page));
    expect(found, JSON.stringify(found)).toEqual([]);
  });

  // [TC-36] Keyboard only: type the address and press Enter.
  test("[MPL349-TC-36] the request can be made with the keyboard alone", async ({ page }) => {
    await page.goto("/forgot-password");
    await page.keyboard.press("Tab");
    await expect(page.getByLabel("Email address")).toBeFocused();
    await page.keyboard.type(newTestmailInbox("kbd").email);
    const asked = page.waitForRequest((r) => /recovery/i.test(r.url()) && r.method() === "POST");
    noteRequest();
    await page.keyboard.press("Enter");
    await asked;
  });

  // [TC-37] A phone viewport: no sideways scrolling and the form is usable.
  test("[MPL349-TC-37] the forgot-password screen fits a phone viewport", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 667 });
    await page.goto("/forgot-password");
    await expect(page.getByLabel("Email address")).toBeVisible();
    await expect(page.getByRole("button", { name: "Send reset link" })).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
  });
});

// [TC-12, 38] No account is created for these: nothing is sent, and the answer is the same.
test.describe("password recovery: addresses with no customer account", () => {
  test.skip(!real(), SKIP_NO_CUSTOMER_SIGNIN);
  test.skip(!testmailEnabled, SKIP_NO_TESTMAIL);

  async function asksForCode(page: Page, email: string): Promise<string> {
    await roomForRequests();
    await page.goto("/forgot-password");
    await page.getByLabel("Email address").fill(email);
    noteRequest();
    await page.getByRole("button", { name: "Send reset link" }).click();
    // The answer comes in a second or two; an assertion (not the test timeout) must end a wait.
    await expect(page).toHaveURL(/\/forgot-password\/sent$/, { timeout: 15_000 });
    await expect(page.getByLabel("Digit 1 of 6")).toBeVisible();
    return (await page.locator("main, body").first().innerText()).replace(/\s+/g, " ");
  }

  test("[MPL349-TC-12] an address Okta does not know gets the same screen as a customer and no email", async ({
    page,
  }) => {
    test.fail(true, DEFECT_NOT_FOUND);
    const inbox = newTestmailInbox("nouser");
    const at = new Date();
    const text = await asksForCode(page, inbox.email);
    expect(text).toContain("Check your email");
    expect(text).toContain("If an account matches");
    // No hint whether the address exists, and the address is not repeated back in full.
    expect(text).not.toContain(inbox.email);
    await expect(waitForEmail(inbox, { receivedAfter: at, timeoutMs: 20_000 })).rejects.toThrow(
      /No email/,
    );
  });

  test("[MPL349-TC-38] a staff address on the customer reset gets the neutral screen and no email", async ({
    page,
  }) => {
    test.fail(true, DEFECT_NOT_FOUND);
    const text = await asksForCode(page, staff.admin.email);
    expect(text).toContain("If an account matches");
    expect(text).not.toContain(staff.admin.email);
  });
});

test.describe("password recovery: a real customer", () => {
  test.skip(!real(), SKIP_NO_CUSTOMER_SIGNIN);
  test.skip(!invitationSendEnabled, SKIP_NO_INVITATION_SEND);
  test.skip(!testmailEnabled, SKIP_NO_TESTMAIL);
  test.describe.configure({ mode: "serial", retries: 0 });

  let c: RealCustomer;
  // The customer's password right now: the one set at activation until a reset changes it.
  let current = "";
  let original = "";
  let resetMail: TestmailEmail;
  // The code that finished the first reset (used up).
  let usedCode = "";
  let registeredScreen = "";
  const web = new URL(urls.web).host;

  async function requestReset(page: Page, email: string): Promise<Date> {
    await roomForRequests();
    await page.goto("/forgot-password");
    await page.getByLabel("Email address").fill(email);
    const at = new Date();
    noteRequest();
    await page.getByRole("button", { name: "Send reset link" }).click();
    await expect(page).toHaveURL(/\/forgot-password\/sent$/, { timeout: 60_000 });
    return at;
  }
  async function typeResetCode(page: Page, code: string) {
    for (let i = 0; i < code.length; i++) {
      await page.getByLabel(`Digit ${i + 1} of 6`).fill(code[i]!);
    }
    await page.getByRole("button", { name: "Continue" }).click();
  }
  async function setNewPassword(page: Page, password: string, confirm = password) {
    await page.getByLabel("New password", { exact: true }).fill(password);
    await page.getByLabel("Confirm new password", { exact: true }).fill(confirm);
    await page.getByRole("button", { name: "Reset password" }).click();
  }
  /** Request a reset and enter its code: lands on "Set a new password". */
  async function toNewPasswordScreen(page: Page) {
    const at = await requestReset(page, c.email);
    await typeResetCode(page, codeIn(await waitForEmail(c.inbox, { receivedAfter: at })));
    await expect(page).toHaveURL(/\/reset-password\/new$/, { timeout: 30_000 });
  }
  async function expectSignedOut(page: Page) {
    expect(await sessionStatus(page)).toBe(401);
  }

  test.beforeAll(async ({ browser }) => {
    test.setTimeout(300_000);
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
    const page = await ctx.newPage();
    try {
      c = await createActiveCustomer(page, "reset");
      original = current = c.password;
    } finally {
      await ctx.close();
    }
  });

  // [TC-01] On the password screen: visible, reachable with Tab, opens the flow.
  test("[MPL349-TC-01] Forgot password is on the password screen and works from the keyboard", async ({
    page,
  }) => {
    await page.goto("/login");
    await enterEmail(page, c.email);
    await expect(page).toHaveURL(/\/login\/password$/, { timeout: 60_000 });
    const link = page
      .getByRole("link", { name: "Forgot password" })
      .or(page.getByRole("button", { name: "Forgot password" }));
    await expect(link).toBeVisible();
    await page.getByLabel("Password", { exact: true }).focus();
    let reached = false;
    for (let i = 0; i < 6 && !reached; i++) {
      await page.keyboard.press("Tab");
      reached = await link.evaluate((el) => el === document.activeElement);
    }
    expect(reached, "Tab reaches Forgot password").toBe(true);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/forgot-password/);
    await expect(page.getByRole("heading", { name: "Reset your password" })).toBeVisible();
  });

  // [TC-02, 03, 12] A customer: confirmation on screen, an Okta email, no secrets in it.
  test("[MPL349-TC-02, 03, 12] a customer gets the confirmation screen and an Okta reset email with no secrets", async ({
    page,
  }) => {
    const at = await requestReset(page, c.email);
    registeredScreen = (await page.locator("main, body").first().innerText()).replace(/\s+/g, " ");
    expect(registeredScreen).toContain("Check your email");
    expect(registeredScreen).toContain("If an account matches");
    // The same screen as an unknown address: masked address only (never the whole one).
    expect(registeredScreen).not.toContain(c.email);
    resetMail = await waitForEmail(c.inbox, { receivedAfter: at });
    expect(Date.now() - at.getTime(), "the email arrives within a minute").toBeLessThan(60_000);
    expect(resetMail.from ?? "").toMatch(/okta/i);
    expect(resetMail.subject ?? "").toMatch(/password reset/i);
    const body = `${resetMail.text ?? ""} ${resetMail.html ?? ""}`;
    expect(body).not.toContain(c.password);
    // Links a customer can follow (href values and URLs in the text), not the HTML DOCTYPE.
    const links = [
      ...(resetMail.html ?? "").matchAll(/href\s*=\s*["'](https?:[^"']+)["']/gi),
      ...(resetMail.text ?? "").matchAll(/https?:\/\/[^\s"'<>)]+/g),
    ].map((m) => m[1] ?? m[0]);
    expect(links.length).toBeGreaterThan(0);
    for (const l of links) expect(l, "every link is https").toMatch(/^https:\/\//);
  });

  // [TC-02] The email's own link. MPL-1030 (the link opens Okta's hosted page) was Rejected on
  // 9 Dec 2026: links are not configurable on the free Okta, so the emailed code is the OnBoard
  // path. The link must still be an https link on the Okta org's own domain and carry a token.
  test("[MPL349-TC-02] the link in the reset email is an https Okta link with a token", async () => {
    const link = (resetMail.text ?? "").match(/https:\/\/\S+\/email\/verify\/\S+/)?.[0];
    expect(link, "the reset link is in the email").toBeTruthy();
    expect(new URL(link!).host).toMatch(/okta\.com$/);
    expect(new URL(link!).pathname.split("/").pop()!.length).toBeGreaterThan(10);
  });

  // [TC-16, 18, 22] A reset that is requested and not completed leaves the account as it was.
  test("[MPL349-TC-16, 18, 22] an unfinished reset leaves the account ACTIVE and the old password working", async ({
    page,
  }) => {
    test.setTimeout(180_000);
    const state = await oktaAccountState(c.email);
    expect(state.status).toBe("ACTIVE");
    await signInReal(page, c, current);
    expect((await oktaAccountState(c.email)).status).toBe("ACTIVE");
  });

  // [TC-17] Six requests in a row: five are answered and the account stays usable; the sixth
  // is stopped by the request limit with its own message (not a silent failure).
  test("[MPL349-TC-17] repeated reset requests do not freeze the account; the limit answers with a message", async ({
    page,
  }) => {
    test.setTimeout(300_000);
    await roomForRequests(5);
    const outcomes: string[] = [];
    for (let i = 0; i < 6; i++) {
      await page.goto("/forgot-password");
      await page.getByLabel("Email address").fill(c.email);
      noteRequest();
      await page.getByRole("button", { name: "Send reset link" }).click();
      outcomes.push(
        await Promise.race([
          page.waitForURL(/\/forgot-password\/sent$/, { timeout: 30_000 }).then(() => "sent"),
          page
            .getByText("Too many attempts. Wait a minute, then try again.")
            .waitFor({ timeout: 30_000 })
            .then(() => "throttled"),
        ]),
      );
    }
    test.info().annotations.push({ type: "outcomes", description: outcomes.join(", ") });
    expect(outcomes.slice(0, 5)).toEqual(["sent", "sent", "sent", "sent", "sent"]);
    expect(outcomes[5]).toBe("throttled");
    expect((await oktaAccountState(c.email)).status).toBe("ACTIVE");
    await page.context().clearCookies();
    await signInReal(page, c, current);
  });

  // [TC-14] Upper case, and spaces around the address.
  test("[MPL349-TC-14] the address in capitals, and with spaces around it, still finds the account", async ({
    page,
  }) => {
    test.setTimeout(180_000);
    for (const typed of [c.email.toUpperCase(), `  ${c.email}  `]) {
      const at = await requestReset(page, typed);
      const mail = await waitForEmail(c.inbox, { receivedAfter: at });
      expect(codeIn(mail)).toMatch(/^\d{6}$/);
    }
  });

  // [TC-20] Four failed sign-ins, then a reset request, then a good sign-in.
  test("[MPL349-TC-20] a reset request after four failed sign-ins does not lock the account", async ({
    page,
  }) => {
    test.setTimeout(240_000);
    await page.goto("/login");
    await enterEmail(page, c.email);
    await expect(page).toHaveURL(/\/login\/password$/, { timeout: 60_000 });
    for (let i = 1; i <= 4; i++) {
      await enterPassword(page, `${current}-wrong-${i}`);
      await expect(
        page.getByText("That password isn't right. Try again or reset your password."),
      ).toBeVisible({ timeout: 30_000 });
      await page.waitForTimeout(1_500);
    }
    await requestReset(page, c.email);
    await page.context().clearCookies();
    expect((await oktaAccountState(c.email)).status).toBe("ACTIVE");
    await signInReal(page, c, current);
  });

  // [TC-24, 29] Wrong email code at sign-in, and where the code goes.
  test("[MPL349-TC-24, 29] a wrong sign-in code is refused, the screen shows only a masked address, a right one works", async ({
    page,
  }) => {
    test.setTimeout(180_000);
    const at = await toCodeScreen(page, c, current);
    const screen = await page.locator("body").innerText();
    expect(screen).not.toContain(c.email);
    expect(screen).not.toContain(c.email.split("@")[0]!);
    await enterCode(page, "000000");
    await expect(page.getByText("That code isn't right")).toBeVisible({ timeout: 30_000 });
    await expect(page).toHaveURL(/\/login\/verify$/);
    await expectSignedOut(page);
    await enterCode(page, codeIn(await waitForEmail(c.inbox, { receivedAfter: at })));
    await expect(page).toHaveURL(/\/home$/, { timeout: 30_000 });
  });

  // [TC-11, 08, 04, 36] Two requests: only the newest code works. Then the policy, then the reset.
  test("[MPL349-TC-04, 08, 11, 36] only the newest reset code works; the new password must meet the policy", async ({
    page,
  }) => {
    test.setTimeout(300_000);
    const atA = await requestReset(page, c.email);
    const codeA = codeIn(await waitForEmail(c.inbox, { receivedAfter: atA }));
    const atB = await requestReset(page, c.email);
    const codeB = codeIn(await waitForEmail(c.inbox, { receivedAfter: atB }));
    expect(codeB).not.toBe(codeA);
    await typeResetCode(page, codeA);
    await expect(page.getByText("That code isn't right")).toBeVisible({ timeout: 30_000 });
    await expect(page).toHaveURL(/\/forgot-password\/sent$/);
    await typeResetCode(page, codeB);
    await expect(page).toHaveURL(/\/reset-password\/new$/, { timeout: 30_000 });

    // [TC-36] the new-password screen
    const found = seriousNotContrast(await axeViolations(page));
    expect(found, JSON.stringify(found)).toEqual([]);

    // [TC-08] Each attempt is refused, and the screen stays.
    const local = c.email.split("@")[0]!;
    const attempts: [string, string, string][] = [
      ["too short", "Sh0rt!x", "Sh0rt!x"],
      ["no capital letter", "all-lowercase-9!", "all-lowercase-9!"],
      ["no number", "No-Numbers-Here!!", "No-Numbers-Here!!"],
      ["no symbol", "NoSymbols12345A", "NoSymbols12345A"],
      ["the user name", `${local}`, `${local}`],
      ["the two do not match", `${newPassword()}`, `${newPassword()}x`],
    ];
    for (const [why, pw, confirm] of attempts) {
      await setNewPassword(page, pw, confirm);
      await expect(page.locator("#new-password-error"), why).toBeVisible({ timeout: 30_000 });
      await expect(page, why).toHaveURL(/\/reset-password\/new$/);
    }
    // The first code still holds the attempt: a good password finishes it [TC-04].
    const fresh = newPassword();
    await setNewPassword(page, fresh);
    await expect(page).toHaveURL(/\/reset-password\/done$/, { timeout: 60_000 });
    await expect(
      page.getByRole("heading", { name: "Your password has been updated" }),
    ).toBeVisible();
    current = fresh;
    usedCode = codeB;
  });

  // [TC-19] An account in a normal state after a completed reset.
  test("[MPL349-TC-19] after a completed reset the account is ACTIVE with a new password date", async () => {
    const state = await oktaAccountState(c.email);
    expect(state.status).toBe("ACTIVE");
    expect(state.passwordChanged).toBeTruthy();
  });

  // [TC-05, 06, 23] MFA after the reset: the new password alone does not sign in.
  test("[MPL349-TC-05, 06, 23] signing in with the new password asks for the second factor, then signs in", async ({
    page,
  }) => {
    test.setTimeout(180_000);
    const at = await toCodeScreen(page, c, current);
    // No session before the second factor.
    await expectSignedOut(page);
    await page.goto("/home");
    await expect(page).not.toHaveURL(/\/home$/, { timeout: 30_000 });
    // Back to the code screen: the attempt is gone, so start again and finish it.
    const again = await toCodeScreen(page, c, current);
    await enterCode(page, codeIn(await waitForEmail(c.inbox, { receivedAfter: again })));
    await expect(page).toHaveURL(/\/home$/, { timeout: 30_000 });
    expect(at.getTime()).toBeLessThan(again.getTime());
  });

  // [TC-07] The old password.
  test("[MPL349-TC-07] the old password no longer signs in", async ({ page }) => {
    await page.goto("/login");
    await enterEmail(page, c.email);
    await expect(page).toHaveURL(/\/login\/password$/, { timeout: 60_000 });
    await enterPassword(page, original);
    await expect(
      page.getByText("That password isn't right. Try again or reset your password."),
    ).toBeVisible({ timeout: 30_000 });
    await expect(page).toHaveURL(/\/login\/password$/);
    await expectSignedOut(page);
  });

  // [TC-09, 08] A code that was used cannot start another reset; the old password is refused.
  test("[MPL349-TC-08, 09] a reset code that was used is refused, and the current password cannot be set again", async ({
    page,
  }) => {
    test.setTimeout(240_000);
    const at = await requestReset(page, c.email);
    await typeResetCode(page, usedCode);
    await expect(page.getByText("That code isn't right")).toBeVisible({ timeout: 30_000 });
    await expect(page).toHaveURL(/\/forgot-password\/sent$/);
    // The new code works; the password just set is refused as a reuse [TC-08].
    await typeResetCode(page, codeIn(await waitForEmail(c.inbox, { receivedAfter: at })));
    await expect(page).toHaveURL(/\/reset-password\/new$/, { timeout: 30_000 });
    await setNewPassword(page, current);
    await expect(page.locator("#new-password-error")).toBeVisible({ timeout: 30_000 });
    await expect(page).toHaveURL(/\/reset-password\/new$/);
    await expectSignedOut(page);
  });

  // [TC-10, 18] Slow: the reset email says its link and code last 5 minutes.
  test("[MPL349-TC-10, 18] an expired reset code is refused with a way to ask for a new one", async ({
    page,
  }) => {
    test.skip(!slowEnabled, SKIP_NO_SLOW);
    test.setTimeout(600_000);
    const at = await requestReset(page, c.email);
    const code = codeIn(await waitForEmail(c.inbox, { receivedAfter: at }));
    await page.waitForTimeout(330_000);
    await typeResetCode(page, code);
    await expect(page).not.toHaveURL(/\/login\/error$|\/reset-password\/new$/, { timeout: 30_000 });
    await expect(
      page.getByRole("button", { name: /Resend|Send a new/ }).or(page.getByText(/expired/i)),
    ).toBeVisible();
    // [TC-18] and the abandoned reset left the account usable.
    expect((await oktaAccountState(c.email)).status).toBe("ACTIVE");
    await page.context().clearCookies();
    await signInReal(page, c, current);
  });

  // [TC-21] A locked account: the reset must not leave a dead end. Okta locks the account after
  // six wrong passwords (MPL-1016: OnBoard still says "That password isn't right" and then ends on
  // the error page). The reset by emailed code is the way out: after it the new password signs in.
  test("[MPL349-TC-21] a reset for a locked account unlocks it, or shows the unlock path", async ({
    page,
  }) => {
    test.fail(
      true,
      "MPL349-D3 (related to MPL-1016): for a locked account the reset request ends on /login/error 'We couldn't sign you in', Contact support is disabled: a dead end",
    );
    test.setTimeout(420_000);
    for (let i = 0; i < 6; i++) {
      await page.context().clearCookies();
      await page.goto("/login");
      await enterEmail(page, c.email);
      await page.waitForURL(/\/login\/(password|error)/, { timeout: 60_000 }).catch(() => {});
      if (!/\/login\/password$/.test(page.url())) break; // already locked at the email step
      await enterPassword(page, `Wrong-${i}-Pass!9x`);
      await page.waitForTimeout(1_500);
    }
    await expect
      .poll(async () => (await oktaAccountState(c.email)).status, { timeout: 30_000 })
      .toMatch(/LOCKED_OUT|ACTIVE/);
    test.info().annotations.push({
      type: "Okta status before the reset",
      description: String((await oktaAccountState(c.email)).status),
    });
    await page.context().clearCookies();
    await toNewPasswordScreen(page);
    const fresh = newPassword();
    await setNewPassword(page, fresh);
    await expect(page).toHaveURL(/\/reset-password\/done$/, { timeout: 60_000 });
    current = fresh;
    expect((await oktaAccountState(c.email)).status).toBe("ACTIVE");
    await page.context().clearCookies();
    await signInReal(page, c, current);
  });
});

// Cases that cannot be automated yet: each waits on a decision or a build that is not there.
// They show as skipped with the reason, so every workbook case is in the suite.
test.describe("password recovery: waiting on decisions", () => {
  const waiting: [string, string, string][] = [
    [
      "TC-30",
      "a lost passkey: sign in with the password and the emailed code, then add a passkey",
      "passkeys are out of scope for the Phase 1 release",
    ],
    [
      "TC-31",
      "a help option is offered when recovery cannot be completed",
      "the help contact path and the screen are not confirmed (MPL-349 open question 1)",
    ],
    [
      "TC-32",
      "choosing help routes the case to the McKesson support group through the ServiceNow category",
      "support group, ServiceNow category and link are unconfirmed (open question 1)",
    ],
    [
      "TC-33",
      "the help hand-off does not expose a password, token or code",
      "blocked with the help hand-off design",
    ],
    [
      "TC-34",
      "a help link failure shows a friendly error with another way to get in touch",
      "blocked with the help hand-off design",
    ],
    [
      "TC-35",
      "each row of the account recovery table matches the screen text and the outcome",
      "the account recovery table is not in the ticket (open question 2)",
    ],
  ];
  for (const [id, title, why] of waiting) {
    test(`[MPL349-${id}] ${title}`, async () => {
      test.fixme(true, why);
    });
  }
});

// Local mock sign-in: the reset is a link, and the screens the mock shows.
test.describe("password recovery: mock sign-in", () => {
  test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);

  // [TC-12] The same screen for a known and an unknown address.
  test("[MPL349-TC-12] a known and an unknown address get the same confirmation text", async ({
    page,
  }) => {
    const texts: string[] = [];
    for (const email of [authData.customer.linked.email, authData.customer.unknown.email]) {
      await page.goto("/forgot-password");
      await page.getByLabel("Email address").fill(email);
      await page.getByRole("button", { name: "Send reset link" }).click();
      await expect(page).toHaveURL(/\/forgot-password\/sent$/, { timeout: 15_000 });
      texts.push((await page.locator("main, body").first().innerText()).replace(/\s+/g, " "));
    }
    expect(texts[0]).toBe(texts[1]);
  });
});
