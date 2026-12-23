import { expect, type Locator, type Page } from "@playwright/test";
import { urls } from "../test-data";

/** The staff dashboards with a case queue (web-internal `features/queue/`), by their path. */
export type QueueDashboard = "onboarding-team-lead" | "onboarding-specialist";

/**
 * The Command Center "My Queue" of the staff app (/internal/dashboard/<role>): the welcome, the queue
 * tabs, the search, the case table and the Team Lead's "Assign owner" drawer (CaseDialogs.tsx).
 * Rows are found by the customer (practice) name, which the console made unique.
 */
export class StaffQueuePage {
  readonly welcome: Locator;
  readonly search: Locator;
  readonly assignDrawer: Locator;
  readonly assignSaveButton: Locator;
  readonly confirmation: Locator;

  constructor(readonly page: Page) {
    this.welcome = page.getByRole("heading", { name: /^Welcome, /, level: 1 });
    this.search = page.getByRole("searchbox", { name: "Search by customer or case number" });
    this.assignDrawer = page.getByRole("dialog", { name: "Assign owner" });
    this.assignSaveButton = this.assignDrawer.getByRole("button", { name: "Assign owner", exact: true });
    this.confirmation = page.getByRole("status").filter({ hasText: / is now assigned to / });
  }

  // ---- Navigation ----------------------------------------------------------------------------

  async open(dashboard: QueueDashboard): Promise<void> {
    await this.page.goto(`${urls.staffWeb}/internal/dashboard/${dashboard}`);
    await expect(this.welcome).toBeVisible({ timeout: 30_000 });
  }

  /** The signed-in staff member's display name, from "Welcome, <name>". */
  async signedInName(): Promise<string> {
    return (await this.welcome.innerText()).replace(/^Welcome,\s*/, "").trim();
  }

  tab(name: string): Locator {
    // A tab reads "<name> <count>", e.g. "My Queue 1".
    return this.page.getByRole("tab", { name: new RegExp(`^${escapeRegExp(name)} \\d+$`) });
  }

  /**
   * The queue is shown: QA draws it as a tab ("My Queue 1", and it must be the selected one), dev draws it as a
   * section of the page named "My Queue" (no tabs). Either layout passes.
   */
  async expectQueue(name: string, timeout = 10_000): Promise<void> {
    const tab = this.tab(name);
    const region = this.page.getByRole("region", { name, exact: true });
    await expect(tab.or(region).first()).toBeVisible({ timeout });
    if (await tab.count()) await expect(tab).toHaveAttribute("aria-selected", "true");
  }

  // ---- Cases ---------------------------------------------------------------------------------

  /** The table row of the customer's case (the practice link matches the name exactly). */
  caseRow(customer: string): Locator {
    return this.page
      .getByRole("row")
      .filter({ has: this.page.getByRole("link", { name: customer, exact: true }) });
  }

  /** The case's "Next step" link: "<customer>. Next step: <what>". */
  nextStep(customer: string, step: string): Locator {
    return this.caseRow(customer).getByRole("link", { name: `${customer}. Next step: ${step}`, exact: true });
  }

  /** The Owner cell's button of an unassigned case. */
  assignButton(customer: string): Locator {
    return this.page.getByRole("button", { name: `Assign owner: ${customer}`, exact: true });
  }

  /** The Owner cell's button of an assigned case. */
  changeOwnerButton(customer: string, owner: string): Locator {
    return this.page.getByRole("button", {
      name: `Change owner, currently ${owner}: ${customer}`,
      exact: true,
    });
  }

  /**
   * Searches the queue for the customer and waits for its case to be listed. A case started a
   * moment ago reaches the queue once the workflow has written it, so the queue is reloaded until
   * then.
   */
  async findCase(dashboard: QueueDashboard, customer: string, timeout = 120_000): Promise<Locator> {
    const row = this.caseRow(customer);
    await expect(async () => {
      await this.open(dashboard);
      await this.search.fill(customer);
      await expect(row).toBeVisible({ timeout: 5_000 });
    }).toPass({ timeout, intervals: [2_000, 5_000, 10_000] });
    return row;
  }

  /** Team Lead: Assign -> pick the specialist in the drawer -> "Assign owner"; waits for the confirmation. */
  async assignOwner(customer: string, owner: string): Promise<void> {
    await this.assignButton(customer).click();
    await expect(this.assignDrawer).toBeVisible();
    // A choice reads "<name> · <n> open case(s)".
    await this.assignDrawer.getByRole("radio", { name: new RegExp(`^${escapeRegExp(owner)} · `) }).check();
    await this.assignSaveButton.click();
    await expect(this.assignDrawer).toBeHidden({ timeout: 30_000 });
    // The confirmation carries its own "Dismiss" button: match the message, not the whole element.
    await expect(this.confirmation.getByText(`${customer} is now assigned to ${owner}.`, { exact: true })).toBeVisible();
  }
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
