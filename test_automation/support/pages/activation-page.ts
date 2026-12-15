import { expect, type Locator, type Page } from "@playwright/test";

/**
 * The account setup screens a customer reaches from the invitation email:
 * /activate?token=... -> /activate/login -> password -> (passkey) -> (emailed code) -> ready.
 *
 * Every selector for these screens lives here (see LoginPage for the sign-in screens).
 */
export class ActivationPage {
  readonly continueButton: Locator;
  readonly skipPasskeyButton: Locator;
  readonly cancelButton: Locator;
  readonly createPasswordField: Locator;
  readonly confirmPasswordField: Locator;

  constructor(readonly page: Page) {
    this.continueButton = page.getByRole("button", { name: "Continue" });
    this.skipPasskeyButton = page.getByRole("button", { name: "Continue without a passkey" });
    this.cancelButton = page.getByRole("button", { name: "Cancel" });
    this.createPasswordField = page.getByLabel("Create Password", { exact: true });
    this.confirmPasswordField = page.getByLabel("Confirm Password", { exact: true });
  }

  codeDigit(n: number): Locator {
    return this.page.getByLabel(`Digit ${n} of 6`);
  }

  // ---- What a person does --------------------------------------------------------------------

  /** Follows the emailed link; lands on the Log In step of setup. */
  async openInvitation(token: string): Promise<void> {
    await this.page.goto(`/activate?token=${encodeURIComponent(token)}`);
    await expect(this.page).toHaveURL(/\/activate\/login$/, { timeout: 30_000 });
  }

  /** Log In step -> step 1 (create a password). */
  async toPasswordStep(): Promise<void> {
    await this.continueButton.click();
    await expect(this.page).toHaveURL(/\/activate\/password$/, { timeout: 30_000 });
    await expect(this.page.getByText("Step 1 of 3")).toBeVisible();
  }

  async createPassword(password: string, confirm = password): Promise<void> {
    await this.createPasswordField.fill(password);
    await this.confirmPasswordField.fill(confirm);
    await this.continueButton.click();
  }

  /** Types the 6 digits (no button pressed). */
  async typeCode(code: string): Promise<void> {
    for (let i = 0; i < code.length; i++) await this.codeDigit(i + 1).fill(code[i]!);
  }

  /** Types the setup code and presses "Verify and finish". */
  async enterSetupCode(code: string): Promise<void> {
    await this.typeCode(code);
    await this.page.getByRole("button", { name: "Verify and finish" }).click();
  }

  /**
   * Step 2 without a passkey. A browser with no passkey device (headless Chromium) leaves the
   * prompt waiting ("Waiting for your device...", Cancel); one that has none at all says so.
   * Either way: "Continue without a passkey". Passkeys are out of scope for Phase 1, so a build
   * that no longer shows the step has nothing to skip.
   */
  async skipPasskey(): Promise<void> {
    await expect(this.page).toHaveURL(/\/activate\/(passkey|second-step|ready)$/, { timeout: 60_000 });
    if (!this.page.url().endsWith("/activate/passkey")) return;
    await expect(this.cancelButton.or(this.skipPasskeyButton)).toBeVisible({ timeout: 30_000 });
    // The prompt can end by itself, which removes Cancel: press it only while the skip is not shown.
    if (!(await this.skipPasskeyButton.isVisible()) && (await this.cancelButton.isVisible())) {
      await this.cancelButton.click({ timeout: 5_000 }).catch(() => {});
    }
    await expect(this.skipPasskeyButton).toBeVisible({ timeout: 30_000 });
    await this.skipPasskeyButton.click();
  }

  /** "You're all set" -> the customer portal. */
  async finishOnReadyScreen(): Promise<void> {
    await this.expectReady();
    await expect(this.page.getByRole("heading", { name: "You're all set" })).toBeVisible();
    const go = this.page.getByRole("button", { name: "Continue to onboarding" });
    await expect(go).not.toHaveAttribute("aria-disabled", "true");
    await go.click();
    await expect(this.page).toHaveURL(/\/home$|\/onboarding/, { timeout: 30_000 });
  }

  async expectReady(timeout = 30_000): Promise<void> {
    await expect(this.page).toHaveURL(/\/activate\/ready$/, { timeout });
  }

  // ---- The whole setup -----------------------------------------------------------------------

  /**
   * From the emailed link to the "ready" screen. `passkey`: "skip" presses "Continue without a
   * passkey" when asked; "approve" leaves the prompt to a virtual authenticator that approves it.
   * `readCode` is called with the time the password was set when the build asks for an emailed code.
   */
  async setUp(
    token: string,
    password: string,
    readCode: (passwordSetAt: Date) => Promise<string>,
    passkey: "skip" | "approve" = "skip",
  ): Promise<void> {
    await this.openInvitation(token);
    await this.toPasswordStep();
    const passwordSetAt = new Date();
    await this.createPassword(password);
    if (passkey === "skip") await this.skipPasskey();
    await expect(this.page).toHaveURL(/\/activate\/(second-step|ready)$/, { timeout: 60_000 });
    if (this.page.url().endsWith("/activate/second-step")) {
      await this.enterSetupCode(await readCode(passwordSetAt));
    }
    await this.expectReady();
  }
}
