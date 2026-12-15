import { expect, type Locator, type Page } from "@playwright/test";

/**
 * The customer sign-in screens (/login, /login/password, /login/verify). Customers and staff both
 * start on the email step; staff are handed off to the staff app after it.
 *
 * Every selector for these screens lives here. When the page text or markup changes, this is the
 * one file to edit; the specs only say what a person does and what they should see.
 */
export class LoginPage {
  readonly emailField: Locator;
  readonly passwordField: Locator;
  readonly continueButton: Locator;
  readonly logInButton: Locator;
  readonly verifyButton: Locator;
  readonly alert: Locator;

  constructor(readonly page: Page) {
    this.emailField = page.getByLabel("Email address");
    this.passwordField = page.getByLabel("Password", { exact: true });
    this.continueButton = page.getByRole("button", { name: "Continue" });
    this.logInButton = page.getByRole("button", { name: "Log In" });
    this.verifyButton = page.getByRole("button", { name: "Verify" });
    this.alert = page.getByRole("alert");
  }

  /** One box of the 6-digit code, counted from 1. */
  codeDigit(n: number): Locator {
    return this.page.getByLabel(`Digit ${n} of 6`);
  }

  async open(): Promise<void> {
    await this.page.goto("/login");
  }

  // ---- What a person does --------------------------------------------------------------------

  async enterEmail(email: string): Promise<void> {
    await this.emailField.fill(email);
    await this.continueButton.click();
  }

  async enterPassword(password: string): Promise<void> {
    await this.passwordField.fill(password);
    await this.logInButton.click();
  }

  /** Types the code digit by digit and presses the button named `button` (default "Verify"). */
  async enterCode(code: string, button: string | RegExp = "Verify"): Promise<void> {
    for (let i = 0; i < code.length; i++) await this.codeDigit(i + 1).fill(code[i]!);
    await this.page.getByRole("button", { name: button }).click();
  }

  // ---- Where a person is ---------------------------------------------------------------------

  async expectEmailStep(timeout?: number): Promise<void> {
    await expect(this.page).toHaveURL(/\/login\/?$/, { timeout });
    await expect(this.emailField).toBeVisible({ timeout });
  }

  async expectPasswordStep(timeout?: number): Promise<void> {
    await expect(this.page).toHaveURL(/\/login\/password$/, { timeout });
  }

  async expectCodeStep(timeout?: number): Promise<void> {
    await expect(this.page).toHaveURL(/\/login\/verify$/, { timeout });
  }

  async expectSignedIn(timeout = 30_000): Promise<void> {
    await expect(this.page).toHaveURL(/\/home$/, { timeout });
  }

  // ---- Paths through the screens -------------------------------------------------------------

  /** /login, then the email; lands on the password step. */
  async toPasswordStep(email: string, timeout?: number): Promise<void> {
    await this.open();
    await this.enterEmail(email);
    await this.expectPasswordStep(timeout);
  }

  /**
   * Email and password; lands on the emailed-code step. Returns the time the password was sent,
   * which is when the code was asked for (to find the right email).
   */
  async toCodeStep(email: string, password: string, timeout?: number): Promise<Date> {
    await this.toPasswordStep(email, timeout);
    const at = new Date();
    await this.enterPassword(password);
    await this.expectCodeStep(timeout);
    return at;
  }

  /** The whole sign-in with known values (the local mock, or a code already read from an email). */
  async signIn(email: string, password: string, code: string): Promise<void> {
    await this.toCodeStep(email, password);
    await this.enterCode(code);
  }
}
