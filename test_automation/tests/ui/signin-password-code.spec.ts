import { knownDefect } from "../../support/known-defect";
import { expect, test } from "../../support/fixtures";
import { sessionStatus, signOut } from "../../support/auth";
import { authData, features, SKIP_NO_MOCK_SIGNIN } from "../../support/test-data";

// Password and emailed code (MPL-347 E5-02 AC3/AC4) on the local mock sign-in,
// where every mock user signs in with the shared password and code from
// test-data/auth.json. The same rules on the real Okta sign-in are covered by
// activation.spec.ts ("a real invitation"). Test case ids in brackets.

const { customer, signin } = authData;

test.describe("sign-in: password and code (mock)", () => {
  test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);

  // [TC-E502-022] The session is a server session behind an HttpOnly cookie.
  test("[MPL339-AC5-10] [MPL339-AC6-05] [MPL347-TC-11, 22] a full sign-in gives a server session behind an HttpOnly cookie", async ({
    page,
    context,
    signIn,
  }) => {
    await signIn({ customer: customer.linked.email });
    await expect(page).toHaveURL(/\/home$/);
    expect(await sessionStatus(page)).toBe(200);
    const session = (await context.cookies()).find((c) => c.name === "bff_customer_session");
    expect(session, "session cookie").toBeTruthy();
    expect(session!.httpOnly).toBe(true);
    expect(session!.sameSite).toBe("Lax");
    expect(session!.value).not.toMatch(/^eyJ/); // not a JWT
  });

  // [TC-E502-026] A wrong password is refused on the password step, with the way to reset it.
  test("[MPL339-AC6-06] [MPL347-TC-26] wrong password shows an error and stays on the password step", async ({
    page,
    login,
  }) => {
    await login.toPasswordStep(customer.linked.email);

    await login.enterPassword(signin.wrongPassword);
    await expect(
      page.getByText("That password isn't right. Try again or reset your password."),
    ).toBeVisible();
    await expect(page).toHaveURL(/\/login\/password$/);
  });

  // [TC-E502-023] Username is the email address, in any letter case.
  test("[MPL347-TC-23] the email in capitals signs in to the same account", async ({ page, signIn }) => {
    await signIn({ customer: customer.linked.email.toUpperCase() });
    await expect(page).toHaveURL(/\/home$/);
  });

  // [TC-E502-024] Fails today: Log In is disabled with no message (MPL-1021).
  test("[MPL347-TC-24] an empty password is stopped with a message", async ({ page, login }) => {
    knownDefect("MPL-1021", "MPL-1021 (MPL347-D7): Log In is disabled, no message");
    await page.goto("/login");
    await login.enterEmail(customer.linked.email);
    await expect(page).toHaveURL(/\/login\/password$/);
    await login.passwordField.press("Enter");
    await expect(page.getByRole("alert")).toBeVisible({ timeout: 5_000 });
  });

  // [TC-E502-024] The code screen cannot be reached without the password.
  test("[MPL347-TC-24] the code screen cannot be opened directly", async ({ page, login }) => {
    await page.goto("/login");
    await login.enterEmail(customer.linked.email);
    await expect(page).toHaveURL(/\/login\/password$/);
    await page.goto("/login/verify");
    await expect(page).not.toHaveURL(/\/login\/verify$/, { timeout: 15_000 });
  });

  // [TC-E502-025] A correct password alone never gives a session.
  test("[MPL347-TC-25] after the password and before the code there is no session", async ({
    page,
    context,
    login,
  }) => {
    await login.toCodeStep(customer.linked.email, signin.password);
    expect(await sessionStatus(page)).toBe(401);
    const tab = await context.newPage();
    await tab.goto("/home");
    await expect(tab).toHaveURL(/\/login$/, { timeout: 15_000 });
    await tab.close();
    await login.enterCode(signin.code);
    await expect(page).toHaveURL(/\/home$/);
    expect(await sessionStatus(page)).toBe(200);
  });

  // [TC-E502-032] The code is asked for at every sign-in.
  test("[MPL347-TC-32] after signing out, the next sign-in asks for the code again", async ({
    page,
    login,
    signIn,
  }) => {
    await signIn({ customer: customer.linked.email });
    await expect(page).toHaveURL(/\/home$/);
    await signOut(page);
    await login.toCodeStep(customer.linked.email, signin.password);
    expect(await sessionStatus(page)).toBe(401);
  });

  // [TC-E502-028, 033] The count goes up; the third wrong code ends the attempt
  // and the correct code no longer works. (The okta_js sign-in on QA never
  // ends the attempt: MPL-1015, checked in activation.spec.ts.)
  test("[MPL339-AC6-06] [MPL347-TC-28, 33] three wrong codes end the attempt and the correct code is then refused", async ({
    page,
    login,
  }) => {
    await login.toCodeStep(customer.linked.email, signin.password);
    await login.enterCode(signin.wrongCode);
    await expect(page.getByText("That code isn't right")).toBeVisible();
    await expect(page.getByText("Attempt 1 of 3.")).toBeVisible();
    await expect(page).toHaveURL(/\/login\/verify$/);
    await login.enterCode("000002");
    await expect(page.getByText("Attempt 2 of 3.")).toBeVisible();
    await login.enterCode("000003");
    await expect(page).not.toHaveURL(/\/login\/verify$/, { timeout: 15_000 });
    if (
      await page
        .getByLabel("Digit 1 of 6")
        .isVisible()
        .catch(() => false)
    ) {
      await login.enterCode(signin.code);
    }
    expect(await sessionStatus(page)).toBe(401);
  });

  // [TC-E502-037, 038] No skip, no other method, no SMS or voice.
  test("[MPL347-TC-37, 38] the code screen offers no way to skip the code and no SMS or voice", async ({
    page,
    context,
    login,
  }) => {
    await login.toCodeStep(customer.linked.email, signin.password);
    await expect(page.getByRole("button")).toHaveText(["Verify", "Resend"]);
    const text = (await page.locator("main").innerText()).toLowerCase();
    expect(text).not.toMatch(/skip|remind me|later|sms|text message|voice|call me/);
    await page.goBack();
    await page.goForward();
    const tab = await context.newPage();
    await tab.goto("/home");
    await expect(tab).toHaveURL(/\/login$/, { timeout: 15_000 });
    expect(await sessionStatus(page)).toBe(401);
  });
});

// Where a customer goes after the sign-in: /me decides (linked to an account, or not).
test.describe("sign-in: landing pages (mock)", () => {
  test.skip(!features.mockSignin, SKIP_NO_MOCK_SIGNIN);

  test("a customer linked to an account lands on home", async ({ page, signIn }) => {
    await signIn({ customer: customer.linked.email });
    await expect(page).toHaveURL(/\/home$/);
  });

  test("a customer with no linked account lands on the no-access screen", async ({
    page,
    signIn,
  }) => {
    await signIn({ customer: customer.unlinked.email });

    await expect(page).toHaveURL(/\/no-access$/);
    await expect(page.getByRole("heading", { name: "No customer account linked" })).toBeVisible();
    await expect(page.getByText(`${customer.unlinked.email} is not linked`)).toBeVisible();
    await expect(page.getByRole("button", { name: "Check again" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  });

  test("signing out from the no-access screen returns to login", async ({ page, signIn }) => {
    await signIn({ customer: customer.unlinked.email });
    await expect(page).toHaveURL(/\/no-access$/);

    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login/);
  });
});
