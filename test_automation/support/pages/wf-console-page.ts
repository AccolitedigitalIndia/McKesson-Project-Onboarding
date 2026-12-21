import { expect, type Locator, type Page } from "@playwright/test";
import { urls } from "../test-data";

/**
 * The Workflow Test Console of the staff app (/internal/admin/console, web-internal
 * `components/console/`). Needs a staff member with `wf_runner.access` (the admin password user).
 *
 * Only what the start of an onboarding needs is here: the "Start an onboarding" tab (StartTab.tsx)
 * and the "Workflows" picker (WorkflowsTab.tsx). Every selector for the console lives in this class.
 */
export class WfConsolePage {
  readonly heading: Locator;
  readonly startTab: Locator;
  readonly workflowsTab: Locator;
  // "Start an onboarding"
  readonly customerName: Locator;
  readonly nameTaken: Locator;
  readonly nameCheckFailed: Locator;
  readonly fireStartButton: Locator;
  readonly startMessage: Locator;
  // "Workflows"
  readonly workflowPicker: Locator;
  readonly workflowOptions: Locator;

  constructor(readonly page: Page) {
    this.heading = page.getByRole("heading", { name: "Workflow Test Console", level: 1 });
    this.startTab = page.getByRole("tab", { name: "Start an onboarding" });
    this.workflowsTab = page.getByRole("tab", { name: "Workflows" });

    this.customerName = page.getByRole("textbox", { name: "Customer name" });
    this.nameTaken = page.getByText("A customer with this name already exists. Choose a different name.");
    this.nameCheckFailed = page.getByText("Could not check the customer name. Try again.");
    this.fireStartButton = page.getByRole("button", { name: "Fire start event" });
    // The start tab's result line (onboarding created, nothing new, or why it was refused).
    this.startMessage = page.getByRole("tabpanel", { name: "Start an onboarding" }).getByRole("status");

    this.workflowPicker = page.getByRole("combobox", { name: "Active workflow" });
    this.workflowOptions = page.getByRole("listbox").getByRole("option");
  }

  // ---- Navigation ----------------------------------------------------------------------------

  async open(): Promise<void> {
    await this.page.goto(`${urls.staffWeb}/internal/admin/console`);
    await expect(this.heading).toBeVisible({ timeout: 30_000 });
  }

  async openStartTab(): Promise<void> {
    await this.startTab.click();
    await expect(this.startTab).toHaveAttribute("aria-selected", "true");
  }

  // ---- Customer name ---------------------------------------------------------------------------

  /**
   * Types the customer name and waits for the console's own uniqueness check (case and spaces
   * ignored, asked of the server). Returns whether the name is free. "Fire start event" stays
   * disabled while the check has not answered for the name as typed, so an enabled button means
   * the check answered "free".
   */
  async enterCustomerName(name: string): Promise<"free" | "taken"> {
    await this.customerName.fill(name);
    let state: "free" | "taken" | "pending" = "pending";
    await expect
      .poll(
        async () => {
          if (await this.nameCheckFailed.isVisible()) throw new Error("the console could not check the customer name");
          if (await this.nameTaken.isVisible()) return (state = "taken");
          return (state = (await this.fireStartButton.isEnabled()) ? "free" : "pending");
        },
        { message: `the console checks the customer name "${name}"`, timeout: 30_000 },
      )
      .not.toBe("pending");
    return state as "free" | "taken";
  }

  /** The customer names of the onboardings the Workflows picker finds for `text` (trashed ones excluded). */
  async customerNamesMatching(text: string): Promise<string[]> {
    await this.workflowsTab.click();
    await expect(this.workflowPicker).toBeEditable({ timeout: 30_000 });
    await this.workflowPicker.fill(text);
    const listbox = this.page.getByRole("listbox");
    await expect(listbox).toBeVisible();
    const labels = await this.workflowOptions.allInnerTexts();
    await this.workflowPicker.press("Escape");
    // An option reads "<customer name> | <label>".
    return labels.map((label) => label.split(" | ")[0]!.trim()).filter(Boolean);
  }

  /**
   * The next unused "<prefix> <n>" (e.g. "Test Demo QA 7"): one above the highest number the
   * Workflows picker knows, then confirmed with the console's uniqueness check, which also sees
   * names the picker does not list (trashed onboardings). Leaves the Start tab open with the name in.
   */
  async nextFreeCustomerName(prefix: string, maxTries = 20): Promise<string> {
    const pattern = new RegExp(`^${escapeRegExp(prefix)}\\s+(\\d+)$`, "i");
    const used = (await this.customerNamesMatching(prefix))
      .map((name) => Number(pattern.exec(name)?.[1] ?? 0))
      .filter((n) => n > 0);
    let n = Math.max(0, ...used) + 1;
    await this.openStartTab();
    for (let tries = 0; tries < maxTries; tries++, n++) {
      const name = `${prefix} ${n}`;
      if ((await this.enterCustomerName(name)) === "free") return name;
    }
    throw new Error(`no free "${prefix} <n>" name found after ${maxTries} tries`);
  }

  // ---- Start ---------------------------------------------------------------------------------

  /**
   * Fires the start event (E01) for the customer name in the Start tab. On success the console
   * switches to the Workflows tab with the new onboarding chosen in the picker.
   */
  async fireStart(customer: string): Promise<void> {
    await expect(this.customerName).toHaveValue(customer);
    await expect(this.fireStartButton).toBeEnabled();
    await this.fireStartButton.click();
    const started = this.workflowsTab.and(this.page.locator('[aria-selected="true"]'));
    await expect(started.or(this.startMessage)).toBeVisible({ timeout: 60_000 });
    if (await this.startMessage.isVisible()) {
      throw new Error(`the start event was not accepted: "${(await this.startMessage.innerText()).trim()}"`);
    }
  }

  /**
   * Waits until the Workflows picker lists an onboarding of the customer. The console does not keep
   * the new onboarding chosen after a start: its list is refreshed a moment later and, until then,
   * the new id is "not in the list" and the choice is dropped (WorkflowsTab.tsx). So the list is
   * refreshed here and searched by name.
   */
  async expectWorkflowListed(customer: string, timeout = 60_000): Promise<void> {
    await this.workflowsTab.click();
    const option = this.workflowOptions.filter({ hasText: new RegExp(`^${escapeRegExp(customer)} \\| `) });
    await expect(async () => {
      await this.page.getByRole("button", { name: "Refresh", exact: true }).click();
      await this.workflowPicker.fill(customer);
      await expect(option).toHaveCount(1, { timeout: 5_000 });
    }).toPass({ timeout, intervals: [2_000, 5_000] });
    await this.workflowPicker.press("Escape");
  }
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
