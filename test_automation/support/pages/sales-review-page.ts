import { expect, type Locator, type Page } from "@playwright/test";
import { urls } from "../test-data";

/**
 * What Sales (role bd.sales_ae) sees once the lookups are done: the dashboard
 * (/internal/dashboard/bd-sales-ae, tab "Start Onboarding") and the case's "Review & release"
 * (/internal/cases/<id>?role=bd-sales-ae). Texts are the ones of web-internal `content/caseCopy.ts`
 * (RELEASE) and `queueCopy.ts`. Rows are found by the customer name the console made unique.
 */
export class SalesReviewPage {
  readonly welcome: Locator;
  readonly search: Locator;
  readonly reviewHeading: Locator;
  readonly overrideDialog: Locator;
  readonly reasonBox: Locator;
  readonly reasonError: Locator;
  /** The drawer's own "Override" button (the one that saves), not the one of the issue row. */
  readonly overrideConfirm: Locator;

  constructor(readonly page: Page) {
    this.welcome = page.getByRole("heading", { name: /^Welcome, /, level: 1 });
    this.search = page.getByRole("searchbox", { name: "Search by customer or case number" });
    this.reviewHeading = page.getByRole("heading", { name: "Review & release" });
    // The Override drawer: "Keeps the opportunity value as is. A reason is required and logged."
    this.overrideDialog = page.getByRole("dialog").filter({ hasText: "A reason is required and logged." });
    this.reasonBox = this.overrideDialog.getByRole("textbox", { name: "Reason" });
    this.reasonError = this.overrideDialog.getByText("Add a reason.");
    this.overrideConfirm = this.overrideDialog.getByRole("button", { name: "Override", exact: true });
  }

  async open(): Promise<void> {
    await this.page.goto(`${urls.staffWeb}/internal/dashboard/bd-sales-ae`);
    await expect(this.welcome).toBeVisible({ timeout: 30_000 });
  }

  /** The "Review & Release" link of the customer's row (the practice link matches the name exactly). */
  reviewLink(customer: string): Locator {
    return this.page
      .getByRole("row")
      .filter({ has: this.page.getByRole("link", { name: customer, exact: true }) })
      .getByRole("link", { name: "Review & Release" });
  }

  /** True when the customer's case is listed for Sales, reloading until `timeout` (the case needs a moment). */
  async waitForReviewTask(customer: string, timeout = 120_000): Promise<void> {
    await expect(async () => {
      await this.open();
      await this.search.fill(customer);
      await expect(this.reviewLink(customer)).toBeVisible({ timeout: 5_000 });
    }).toPass({ timeout, intervals: [2_000, 5_000, 10_000] });
  }

  /** How many rows of the customer the Sales list shows (one review task per case: expect 1). */
  async reviewRowCount(customer: string): Promise<number> {
    return this.page
      .getByRole("row")
      .filter({ has: this.page.getByRole("link", { name: customer, exact: true }) })
      .count();
  }

  async openReview(customer: string): Promise<void> {
    await this.reviewLink(customer).click();
    await expect(this.reviewHeading).toBeVisible({ timeout: 30_000 });
  }

  /** The Override button of an open issue, e.g. "Override: NPI registry". */
  overrideButton(): Locator {
    return this.page.getByRole("button", { name: /^Override: / }).first();
  }

  /**
   * The three things Sales can do with the case after the review: release, rerun the lookups, cancel.
   * "Start Onboarding" is on the page twice (the "Ready to release" next-step card and the review
   * section): the first one is enough to show release is offered.
   */
  releaseButton(): Locator {
    return this.page.getByRole("button", { name: "Start Onboarding", exact: true }).first();
  }
  otherAnswers(): Locator {
    return this.page.getByText("Run the lookups again or cancel the case");
  }

  // --- MPL-1062: the review task's answers (Tasks tab, "Respond" dialog) -------------------------------
  // The review page has no "Correct the customer data" action on QA; the three answers are the radios
  // of the task's Respond dialog, and Submit sends the answer at once (no second confirm).

  /** The "Run the lookups again or cancel the case" link of the review page opens the case's Tasks tab. */
  async openTasksTab(): Promise<void> {
    await this.otherAnswers().click();
    await expect(this.page).toHaveURL(/tab=tasks/);
    await expect(this.respondButton()).toBeVisible({ timeout: 30_000 });
  }

  respondButton(): Locator {
    // The accessible name is "Respond: <task title>"; one open review task per case.
    return this.page.getByRole("button", { name: /^Respond/ });
  }

  respondDialog(): Locator {
    return this.page.getByRole("dialog").filter({ hasText: "Respond to task" });
  }

  async openRespond(): Promise<void> {
    await this.respondButton().click();
    await expect(this.respondDialog()).toBeVisible();
  }

  answerRadio(answer: "Release to the customer (the launch)" | "Run the lookups again" | "Cancel the case"): Locator {
    return this.respondDialog().getByRole("radio", { name: answer });
  }

  /** The dialog's text area: "Note (optional)" for release and rerun, "Reason" (required) for cancel. */
  respondText(): Locator {
    return this.respondDialog().getByRole("textbox");
  }

  /** Close the dialog without answering (its own Cancel button, not the "Cancel the case" answer). */
  async closeRespond(): Promise<void> {
    await this.respondDialog().getByRole("button", { name: "Cancel", exact: true }).click();
    await expect(this.respondDialog()).toBeHidden();
  }

  /** Close the dialog with the X at its top right (it has no text, so it is found by its "close" name). */
  async closeRespondWithX(): Promise<void> {
    await this.respondDialog().getByRole("button", { name: /close/i }).click();
    await expect(this.respondDialog()).toBeHidden();
  }

  /** Submit with no answer chosen: the dialog stays open and says an answer is required. */
  async submitWithoutAnswer(): Promise<void> {
    await this.respondDialog().getByRole("button", { name: "Submit", exact: true }).click();
  }

  /** Answer "Run the lookups again". Never use this for release or cancel: they cannot be undone. */
  async submitRerun(note: string): Promise<void> {
    await this.answerRadio("Run the lookups again").check();
    await this.respondText().fill(note);
    await this.respondDialog().getByRole("button", { name: "Submit", exact: true }).click();
    await expect(this.respondDialog()).toBeHidden({ timeout: 30_000 });
  }

  /** Text the review page shows for the Not enriched marker (none expected when every source answered). */
  notEnrichedMarker(): Locator {
    return this.page.getByText(/not enriched/i);
  }
}
