import { expect, type Locator, type Page } from "@playwright/test";

/** The forgot-password screens: /forgot-password -> /forgot-password/sent -> code -> new password. */
export class RecoveryPage {
  readonly emailField: Locator;
  readonly sendButton: Locator;
  readonly continueButton: Locator;
  readonly newPasswordField: Locator;
  readonly confirmNewPasswordField: Locator;
  readonly resetButton: Locator;

  constructor(readonly page: Page) {
    this.emailField = page.getByLabel("Email address");
    this.sendButton = page.getByRole("button", { name: "Send reset link" });
    this.continueButton = page.getByRole("button", { name: "Continue" });
    this.newPasswordField = page.getByLabel("New password", { exact: true });
    this.confirmNewPasswordField = page.getByLabel("Confirm new password", { exact: true });
    this.resetButton = page.getByRole("button", { name: "Reset password" });
  }

  codeDigit(n: number): Locator {
    return this.page.getByLabel(`Digit ${n} of 6`);
  }

  async open(): Promise<void> {
    await this.page.goto("/forgot-password");
  }

  /** Types the address and presses "Send reset link". Returns the time just before the press. */
  async requestReset(email: string): Promise<Date> {
    await this.emailField.fill(email);
    const at = new Date();
    await this.sendButton.click();
    return at;
  }

  async expectSent(timeout = 60_000): Promise<void> {
    await expect(this.page).toHaveURL(/\/forgot-password\/sent$/, { timeout });
  }

  async enterCode(code: string): Promise<void> {
    for (let i = 0; i < code.length; i++) await this.codeDigit(i + 1).fill(code[i]!);
    await this.continueButton.click();
  }

  async setNewPassword(password: string, confirm = password): Promise<void> {
    await this.newPasswordField.fill(password);
    await this.confirmNewPasswordField.fill(confirm);
    await this.resetButton.click();
  }
}
