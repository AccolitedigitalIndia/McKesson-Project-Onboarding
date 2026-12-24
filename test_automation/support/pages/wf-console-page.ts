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
  readonly contactEmail: Locator;
  readonly npi: Locator;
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
    // Made from the customer name (contact@<initials>.accolite.com) until a person types their own.
    this.contactEmail = page.getByRole("textbox", { name: "Contact email" });
    // A random registry NPI by default since dev #182 (1234567893 before): see test-data `NPI_*`.
    this.npi = page.getByRole("textbox", { name: /^Organization NPI/ });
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
    // The Workflows list can still be loading on the first look: it then holds no name, the count starts at 1 and
    // every try is taken. So the list is read again (up to three rounds) before giving up.
    for (let round = 0; round < 3; round++) {
      const used = (await this.customerNamesMatching(prefix))
        .map((name) => Number(pattern.exec(name)?.[1] ?? 0))
        .filter((n) => n > 0);
      let n = Math.max(0, ...used) + 1;
      await this.openStartTab();
      for (let tries = 0; tries < maxTries; tries++, n++) {
        const name = `${prefix} ${n}`;
        if ((await this.enterCustomerName(name)) === "free") return name;
      }
      await this.page.waitForTimeout(3_000);
    }
    throw new Error(`no free "${prefix} <n>" name found after ${maxTries} tries`);
  }

  // ---- Start ---------------------------------------------------------------------------------

  /**
   * Fires the start event (E01) for the customer name in the Start tab. On success the console
   * switches to the Workflows tab with the new onboarding chosen in the picker. `npi` replaces the
   * console's own NPI: pass `NPI_NOT_IN_REGISTRY` or `NPI_IN_REGISTRY` (test-data) when the test
   * depends on what the NPI lookup answers; without it the console's default is sent.
   */
  async fireStart(customer: string, opts: { contactEmail?: string; npi?: string } = {}): Promise<void> {
    await expect(this.customerName).toHaveValue(customer);
    if (opts.npi) {
      await this.npi.fill(opts.npi);
      await expect(this.npi).toHaveValue(opts.npi);
    }
    if (opts.contactEmail) {
      // The invitation goes to this address (a real e-mail on dev): a test alias, never a person's own address.
      await this.contactEmail.fill(opts.contactEmail);
      await expect(this.contactEmail).toHaveValue(opts.contactEmail);
    }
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

  // ---- A started onboarding: the lookups the console answers by hand --------------------------

  /** Chooses the onboarding of `customer` in the Workflows picker (the console does not keep a new one chosen). */
  async selectWorkflow(customer: string): Promise<void> {
    await this.expectWorkflowListed(customer);
    await this.workflowsTab.click();
    await this.workflowPicker.fill(customer);
    await this.workflowOptions.filter({ hasText: new RegExp(`^${escapeRegExp(customer)} \\| `) }).click();
    await expect(this.page.getByText("Case state")).toBeVisible({ timeout: 30_000 });
  }

  /** The "Needs your choice" card of one outside system, e.g. "LexisNexis" or "HIBCC". */
  lookupCard(system: "LexisNexis" | "HIBCC"): Locator {
    return this.taskCard(`${system} lookup: does it know this customer?`);
  }

  /** An open task with answer buttons (TaskRow.tsx): a <div> with the task title in bold and an Answer button. */
  taskCard(title: string): Locator {
    return this.page
      .locator("div")
      .filter({ has: this.page.getByText(title, { exact: true }) })
      .filter({ has: this.page.getByRole("button", { name: "Answer", exact: true }) })
      .last();
  }

  /**
   * Waits until the open task `title` is listed for the onboarding. The console does not refresh by
   * itself quickly (a deployed target needs up to a minute), so the onboarding is chosen again until
   * the task shows.
   */
  async waitForTask(customer: string, title: string, timeout = 120_000): Promise<Locator> {
    const heading = this.page.getByText(title, { exact: true });
    await expect(async () => {
      await this.selectWorkflow(customer);
      await expect(heading.first()).toBeVisible({ timeout: 4_000 });
    }).toPass({ timeout, intervals: [3_000, 5_000, 10_000] });
    return this.taskCard(title);
  }

  /**
   * Picks an answer of an open task, fills what it asks for (a reason, or a value in every empty box)
   * and presses Answer. Returns the card's own status line (e.g. "Answered Fields corrected." or the
   * console's refusal such as "A reason is required for this answer.").
   */
  async answerTask(
    card: Locator,
    label: string,
    opts: { reason?: string; fill?: (placeholder: string) => string } = {},
  ): Promise<string> {
    await card.getByRole("group", { name: "Answers" }).getByRole("button", { name: label, exact: true }).click();
    const reason = card.getByRole("textbox", { name: "Reason" });
    if (opts.reason !== undefined && (await reason.count())) await reason.fill(opts.reason);
    if (opts.fill) {
      const boxes = card.getByRole("textbox");
      for (let i = 0; i < (await boxes.count()); i++) {
        const box = boxes.nth(i);
        // "Reason" is filled above; "Data received (JSON)" (a lookup answered by a person, dev #182) is
        // optional and takes a JSON object, so a placeholder-made value would be refused.
        const label = await box.getAttribute("aria-label");
        if (label === "Reason" || label === "Data received (JSON)") continue;
        await box.fill(opts.fill((await box.getAttribute("placeholder")) ?? ""));
      }
    }
    await card.getByRole("button", { name: "Answer", exact: true }).click();
    const status = card.getByRole("status");
    await expect(status).toBeVisible({ timeout: 30_000 });
    return (await status.innerText()).trim();
  }

  /**
   * Answers a simulated lookup in "Needs your choice". HIBCC "Found" asks for a HIN first
   * (the console refuses without one); an odd last digit means the simulated HIBCC finds it.
   * The card's own status line then reads "Answered <label>." (TaskRow.tsx).
   */
  async answerLookup(
    system: "LexisNexis" | "HIBCC",
    answer: "Found" | "Not found" | "Unexpected error",
    hin = "HIN1234",
  ): Promise<void> {
    const card = this.lookupCard(system);
    await card.getByRole("group", { name: "Answers" }).getByRole("button", { name: answer, exact: true }).click();
    if (system === "HIBCC" && answer === "Found") await card.getByPlaceholder("HIN number").fill(hin);
    await card.getByRole("button", { name: "Answer", exact: true }).click();
    await expect(card.getByRole("status")).toContainText(`Answered ${answer}.`, { timeout: 30_000 });
  }

  // ---- Time, events and simulated outside systems of the chosen onboarding --------------------------

  /** A card of the chosen onboarding's detail view: a <section> with the title as its <h2> (consoleParts.tsx). */
  card(title: string): Locator {
    return this.page.locator("section").filter({ has: this.page.getByRole("heading", { name: title, exact: true }) }).first();
  }

  /** A simulated outside-system task ("Needs your choice") that is answered with a plain Approve button. */
  approvalCard(title: string): Locator {
    return this.page
      .locator("div")
      .filter({ has: this.page.getByText(title, { exact: true }) })
      .filter({ has: this.page.getByRole("button", { name: "Approve", exact: true }) })
      .last();
  }

  /** Presses Approve on a simulated task and returns the card's own status line. */
  async approveTask(title: string): Promise<string> {
    const card = this.approvalCard(title);
    await card.getByRole("button", { name: "Approve", exact: true }).click();
    const status = card.getByRole("status");
    await expect(status).toBeVisible({ timeout: 30_000 });
    return (await status.innerText()).trim();
  }

  /** The "Scheduled events" table (WorkflowDetailView.tsx), cancelled events are not listed by the console. */
  async scheduledEvents(): Promise<ScheduledEventRow[]> {
    const table = this.page
      .getByRole("table")
      .filter({ has: this.page.getByRole("columnheader", { name: "Scheduled by" }) });
    await expect(table).toBeVisible({ timeout: 30_000 });
    return table.locator("tbody tr").evaluateAll((trs) =>
      trs.map((tr) => {
        const td = Array.from(tr.querySelectorAll("td")).map((c) => (c.textContent ?? "").replace(/\s+/g, " ").trim());
        return { event: (td[0] ?? "").replace(/^Event\s*/, ""), scheduledBy: td[1] ?? "", due: td[2] ?? "", status: td[3] ?? "" };
      }),
    );
  }

  /**
   * "Dev only: as if time had passed": pulls every waiting event of this onboarding `days` day(s)
   * closer and delivers the ones that are due. Cumulative: each press moves the clock on again.
   */
  async moveTime(days: 1 | 2 | 3 | 8 | 15 | 30): Promise<void> {
    const button = this.page.getByRole("button", { name: `+${days} day${days > 1 ? "s" : ""}`, exact: true });
    await button.click();
    await expect(button).toBeEnabled({ timeout: 60_000 });
  }

  /** The onboarding id of a customer's case, from the console's case list (GET /wfr/cases). */
  async onboardingId(customer: string): Promise<string> {
    const res = await this.page.request.get(`${urls.staffWeb}/wfr/cases`);
    expect(res.ok(), "the console's case list answers").toBe(true);
    const cases = (await res.json()) as { onboarding_id: string; customer_name: string | null }[];
    const found = cases.find((c) => (c.customer_name ?? "").trim().toLowerCase() === customer.trim().toLowerCase());
    if (!found) throw new Error(`no case named "${customer}" in the console's case list`);
    return found.onboarding_id;
  }

  /**
   * MOCKS an outside system: sends any event of the catalogue to the event door (POST /wfr/events) as
   * if that system had sent it, the way the console's payload editor does. Used for what QA's
   * simulated outside systems do not raise by themselves (the Okta bounce, the invitation-sent event
   * of a resend). It tests how the workflow reacts to the event, not the system that would send it.
   * Returns the runner's answer: "accepted", "duplicate" or "ignored".
   */
  async sendEvent(customer: string, eventType: string, dedupeKey = `mpl-qa-${eventType}-${Date.now()}`): Promise<string> {
    const res = await this.page.request.post(`${urls.staffWeb}/wfr/events`, {
      data: { event_type: eventType, dedupe_key: dedupeKey, subject: { onboarding_id: await this.onboardingId(customer) } },
      headers: { Origin: new URL(urls.staffWeb).origin },
    });
    expect(res.ok(), `the event door accepts ${eventType} (${res.status()})`).toBe(true);
    return String(((await res.json()) as { status?: string }).status);
  }

  /**
   * Posts an event to the event door and returns what the door answered, without failing on a refusal
   * (a hold or a resume is sent by the Command Center, so the door may refuse it for a staff console).
   * `extra` adds the optional fields of the event (`actor`, `reason`, ...).
   */
  async postEvent(
    customer: string,
    eventType: string,
    opts: { dedupeKey?: string; extra?: Record<string, unknown> } = {},
  ): Promise<{ http: number; status: string; detail: string }> {
    const res = await this.page.request.post(`${urls.staffWeb}/wfr/events`, {
      data: {
        event_type: eventType,
        dedupe_key: opts.dedupeKey ?? `mpl-qa-${eventType}-${Date.now()}`,
        subject: { onboarding_id: await this.onboardingId(customer) },
        ...opts.extra,
      },
      headers: { Origin: new URL(urls.staffWeb).origin },
    });
    let body: { status?: string; detail?: unknown; error?: { code?: string } } = {};
    try {
      body = (await res.json()) as typeof body;
    } catch {
      /* not JSON */
    }
    return {
      http: res.status(),
      status: String(body.status ?? ""),
      // a code or a short word only: never the body (it can hold ids or text from the service)
      detail: String(body.error?.code ?? (typeof body.detail === "string" ? body.detail.slice(0, 80) : "")),
    };
  }

  /** The events the "Play an event" card offers right now (what a started step waits for). */
  async playableEvents(): Promise<string[]> {
    const card = this.page.locator("div").filter({ has: this.page.getByText("Play an event", { exact: true }) }).last();
    return (await card.getByRole("button").allInnerTexts()).map((t) => t.replace(/\s+/g, " ").replace(/^Event\s*/, "").trim());
  }

  /**
   * Plays an event of an outside system (opens its payload dialog, fires it). Returns the payload
   * text that was sent, so the same text can be sent again (same dedupe key = a replay).
   */
  async playEvent(eventType: string, opts: { payloadText?: string } = {}): Promise<string> {
    const card = this.page.locator("div").filter({ has: this.page.getByText("Play an event", { exact: true }) }).last();
    await card.getByRole("button", { name: new RegExp(`${escapeRegExp(eventType)}`) }).first().click();
    const box = this.page.getByRole("textbox", { name: "Event payload" });
    await expect(box).toBeVisible();
    if (opts.payloadText !== undefined) await box.fill(opts.payloadText);
    const sent = await box.inputValue();
    await this.page.getByRole("button", { name: "Fire this payload" }).click();
    await expect(box).toBeHidden({ timeout: 30_000 });
    return sent;
  }

  // ---- Inbox and Outbox of the chosen onboarding (LogTabs.tsx) -----------------------------------

  /** The table of one log tab as text cells per row (header excluded), reloaded until it has rows. */
  private async logCells(tab: "Inbox" | "Outbox"): Promise<string[][]> {
    await this.page.getByRole("tab", { name: tab, exact: true }).click();
    const panel = this.page.getByRole("tabpanel", { name: tab, exact: true });
    const rows = panel.getByRole("table").locator("tbody tr");
    let cells: string[][] = [];
    await expect(async () => {
      const refresh = panel.getByRole("button", { name: "Refresh", exact: true });
      if (await refresh.count()) await refresh.click();
      await expect(rows.first()).toBeVisible({ timeout: 5_000 });
      cells = await rows.evaluateAll((trs) =>
        trs.map((tr) => Array.from(tr.querySelectorAll("td")).map((td) => (td.textContent ?? "").replace(/\s+/g, " ").trim())),
      );
    }).toPass({ timeout: 60_000, intervals: [1_000, 3_000, 5_000] });
    return cells;
  }

  /** Inbox: every event the onboarding received, newest first, with the actions it triggered. */
  async inboxRows(): Promise<InboxRow[]> {
    return (await this.logCells("Inbox")).map(([received, step, event, action, status, error]) => ({
      received: received ?? "",
      step: step ?? "",
      // The tag is "<b>Event</b>name" with no space between them in the page text.
      event: (event ?? "").replace(/^Event\s*/, ""),
      action: action ?? "",
      status: status ?? "",
      error: error ?? "",
    }));
  }

  /** Outbox: every call the onboarding queued ("mock" tag removed from the action), newest first. */
  async outboxRows(): Promise<OutboxRow[]> {
    return (await this.logCells("Outbox")).map(([queued, step, type, action, goesTo, status, error, sent]) => ({
      queued: queued ?? "",
      step: step ?? "",
      type: type ?? "",
      // A simulated call has a "mock" tag right after the name, with no space in the page text.
      action: (action ?? "").replace(/\s*mock$/, ""),
      goesTo: goesTo ?? "",
      status: status ?? "",
      error: error ?? "",
      sent: sent ?? "",
    }));
  }

  /** The Values (JSON) box of the Start tab (the only text area there). */
  get valuesJson(): Locator {
    return this.page.getByRole("tabpanel", { name: "Start an onboarding" }).locator("textarea");
  }

  /** The line under a "Needs your choice" task: what the console sent to the outside system. */
  async lookupContext(system: "LexisNexis" | "HIBCC"): Promise<string> {
    return (await this.lookupCard(system).innerText()).replace(/\s+/g, " ");
  }
}

export type InboxRow = {
  received: string;
  step: string;
  event: string;
  action: string;
  status: string;
  error: string;
};
export type ScheduledEventRow = { event: string; scheduledBy: string; due: string; status: string };
export type OutboxRow = {
  queued: string;
  step: string;
  type: string;
  action: string;
  goesTo: string;
  status: string;
  error: string;
  sent: string;
};

/** "2026-12-22 14:45:27" as the console prints it, to a time in ms. */
export function logTime(text: string): number {
  return new Date(text.replace(" ", "T")).getTime();
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
