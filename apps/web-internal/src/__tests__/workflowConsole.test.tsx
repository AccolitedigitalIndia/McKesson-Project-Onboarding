import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { OutboxTab } from "../components/console/LogTabs";
import { StartTab } from "../components/console/StartTab";
import { WorkflowsTab } from "../components/console/WorkflowsTab";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The console's screens: the real components and the real calls, fetch replaced by a fake of the
// runner as bff-internal's `/wfr` proxy shows it.
const BASE = "/wfr";
const CONSOLE = BASE;

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const WORKFLOWS = [
  {
    onboarding_id: "o1",
    opportunity_id: "006-1111",
    customer_name: "Patel Ophthalmology",
    label: "006-1111 (independent_pharmacy, started today)",
    status: "in_progress",
    started_at: "2026-01-01T10:00:00Z",
    customer_type: "independent_pharmacy",
    workflow: "onboarding_v2",
    version_no: 1,
  },
  {
    onboarding_id: "o2",
    opportunity_id: "006-2222",
    label: "006-2222 (gpo, started today)",
    status: "in_progress",
    started_at: "2026-01-02T10:00:00Z",
    customer_type: "gpo",
    workflow: "onboarding_v2",
    version_no: 1,
  },
];

const detail = (id: string) => ({
  onboarding_id: id,
  opportunity_id: id === "o1" ? "006-1111" : "006-2222",
  tenant_code: "T1",
  status: "in_progress",
  owning_tenant: "Provider Solutions",
  started_at: "2026-01-01T10:00:00Z",
  customer_type: "independent_pharmacy",
  workflow: "onboarding_v2",
  version_no: 1,
  snapshot_sha256: "abc",
  snapshot_ok: true,
  step_instances: [
    {
      code: "S01",
      name: "ON SVOC",
      status: "in_progress",
      run_no: 1,
      waiting_on: [],
      started_at: "2026-01-01T10:00:00Z",
      done_at: null,
      mocks: ["lookup: simulated"],
    },
    {
      code: "S02",
      name: "Invitation",
      status: "in_progress",
      run_no: 1,
      waiting_on: [],
      started_at: "2026-01-01T10:05:00Z",
      done_at: null,
      mocks: [],
    },
  ],
  actions_queued: [],
  steps: [],
  facts: {},
  expected_events: [
    {
      event_type: "okta.user.activated",
      status: null,
      description: "The customer signed in",
      sends_values: false,
      sends_identifiers: false,
      for_steps: ["S02"],
      for_needs: ["signed in"],
      values_template: {},
      identifiers_template: {},
    },
    {
      event_type: "adapters.npi.looked_up",
      status: null,
      description: null,
      sends_values: false,
      sends_identifiers: false,
      for_steps: ["S01"],
      for_needs: [],
      values_template: {},
      identifiers_template: {},
    },
  ],
  required_documents: [],
  scheduled_events: [],
});

const TASKS = [
  {
    task_id: "t-person",
    onboarding_id: "o1",
    opportunity_id: "006-1111",
    step: "S01",
    role: "sales",
    user_type: "internal",
    simulated: false,
    title: "Review the opportunity",
    context: { Customer: "Patel" },
    status: "open",
    completion_event_type: "sales.reviewed",
    asks_identifiers: [],
    asks_values: ["review_note"],
    answer_options: [],
  },
  {
    task_id: "t-sim",
    onboarding_id: "o1",
    opportunity_id: "006-1111",
    step: "S02",
    role: "adapter",
    user_type: null,
    simulated: true,
    title: "HIBCC lookup",
    context: {},
    status: "open",
    completion_event_type: "hibcc.hin.issued",
    asks_identifiers: [],
    asks_values: [],
    answer_options: [
      { status: "issued", label: "HIN issued", ask_identifiers: ["hin"] },
      { status: "none", label: "No HIN", requires_note: true },
    ],
  },
  {
    task_id: "t-upload",
    onboarding_id: "o1",
    opportunity_id: "006-1111",
    step: "S02",
    role: "primary",
    user_type: "external",
    simulated: false,
    title: "Upload the W-9",
    context: { "Document type": "w_9" },
    status: "open",
    completion_event_type: null,
    asks_identifiers: [],
    asks_values: [],
    answer_options: [],
  },
];

const OUTBOX = [
  {
    action_id: "a-dead",
    description: "",
    opportunity_id: "006-1111",
    step: "S01",
    action_type: "call_adapter",
    what: "lexisnexis.lookup",
    goes_to: "lexisnexis",
    status: "dead_letter",
    attempts: 5,
    error: "timeout",
    mock: "simulated",
    created_at: "2026-01-01T10:00:00Z",
    sent_at: null,
  },
  {
    action_id: "a-done",
    description: "",
    opportunity_id: "006-1111",
    step: "S01",
    action_type: "create_task",
    what: "Review",
    goes_to: "sales",
    status: "done",
    attempts: 1,
    error: null,
    mock: null,
    created_at: "2026-01-01T10:00:00Z",
    sent_at: "2026-01-01T10:00:01Z",
  },
];

interface Call {
  method: string;
  url: string;
  body: unknown;
}
let calls: Call[];
let nameChecks: URLSearchParams[];
let qc: QueryClient;
let container: HTMLDivElement;
let root: Root;
let eventAnswer: Record<string, unknown>;
let detailOverride: Record<string, unknown> | null;
let tasksOverride: unknown[] | null;

const fetchFake = vi.fn(async (url: string, init?: RequestInit) => {
  const method = init?.method ?? "GET";
  const body = init?.body ? JSON.parse(String(init.body)) : undefined;
  calls.push({ method, url, body });
  const [path = "", query = ""] = url.split("?");
  const params = new URLSearchParams(query);
  if (path === `${CONSOLE}/cases`) return json(200, WORKFLOWS);
  if (path === `${CONSOLE}/cases/o1`) return json(200, { ...detail("o1"), ...detailOverride });
  if (path === `${CONSOLE}/cases/o2`) return json(200, detail("o2"));
  if (path === `${BASE}/tasks`) {
    return json(200, params.get("onboarding_id") === "o1" ? (tasksOverride ?? TASKS) : []);
  }
  if (path.endsWith("/milestones")) {
    return json(200, {
      onboarding_id: "o1",
      functions: [
        {
          key: "credit",
          label: "Credit",
          status: "in_progress",
          done_count: 1,
          total: 2,
          milestones: [
            { key: "m1", label: "Application received", done: true, next: false },
            { key: "m2", label: "Decision made", done: false, next: true },
          ],
        },
      ],
    });
  }
  if (path === `${CONSOLE}/start-options`) {
    return json(200, {
      event_type: "salesforce.opportunity.secure_voc",
      customer_types: ["gpo", "independent_pharmacy"],
    });
  }
  if (path === `${CONSOLE}/salesforce-id`) {
    return json(200, {
      id: params.get("id"),
      kind: "new",
      name: null,
      opportunity_id: null,
      onboardings: 0,
    });
  }
  if (path === `${CONSOLE}/customer-name`) {
    const name = params.get("name") ?? "";
    nameChecks.push(params); // asserted in the test body: a throw here would only be a 500
    if (name === "Broken Co") return json(500, { error: { message: "down" } });
    return json(200, { name, taken: name === "Taken Co" });
  }
  if (path === `${CONSOLE}/tenant-code`) {
    return json(200, {
      opportunity_id: params.get("opportunity_id"),
      tenant_code: params.get("code") ?? "OPP_CODE",
      simulated_hibcc_finds_a_hin: true,
    });
  }
  if (path === `${CONSOLE}/outbox`) return json(200, OUTBOX);
  if (path === `${CONSOLE}/inbox`) return json(200, []);
  if (path === `${BASE}/events` && method === "POST") return json(202, eventAnswer);
  if (path === `${BASE}/tasks/t-sim/approve` || path === `${BASE}/tasks/t-person/approve`) {
    return json(200, {
      event: { inbox_uid: "i1", status: "accepted", onboarding_case_uid: "o1", started: false },
    });
  }
  if (path === `${BASE}/documents/upload`) return json(201, { version_no: 1, scan: "clean" });
  if (path === `${BASE}/outbox/a-dead/retry`) return json(200, {});
  if (path === `${CONSOLE}/cases/o1/move-time`) return json(200, {});
  return json(404, { error: { message: `no fake for ${method} ${path}` } });
});

beforeEach(() => {
  calls = [];
  detailOverride = null;
  tasksOverride = null;
  nameChecks = [];
  eventAnswer = { inbox_uid: "i9", status: "accepted", onboarding_case_uid: "o2", started: true };
  vi.stubGlobal("fetch", fetchFake);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  fetchFake.mockClear();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const pause = (ms: number) => act(async () => void (await new Promise((r) => setTimeout(r, ms))));
async function quiet() {
  for (let i = 0; i < 8; i++) await pause(10);
}

async function render(node: React.ReactNode) {
  await act(async () => {
    root.render(<QueryClientProvider client={qc}>{node}</QueryClientProvider>);
  });
  await quiet();
}

const button = (label: string) =>
  [...container.querySelectorAll("button")].find((b) => b.textContent?.trim() === label)!;
const field = (label: string) =>
  container.querySelector(`[aria-label="${label}"]`) as HTMLInputElement | HTMLTextAreaElement;

/** Waits until a button is enabled (the Start button waits for the customer-name check). */
async function ready(label: string) {
  for (let i = 0; i < 200 && button(label).disabled; i++) await pause(10);
  expect(button(label).disabled).toBe(false);
}

async function press(label: string) {
  await act(async () => {
    button(label).click();
  });
  await quiet();
}

async function type(el: HTMLInputElement | HTMLTextAreaElement, text: string) {
  await act(async () => {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(proto.prototype, "value")!.set!.call(el, text);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

const posted = (suffix: string) =>
  calls.filter((c) => c.method === "POST" && c.url.endsWith(suffix));

function Workflows({ initial = "o1" }: { initial?: string }) {
  const [selectedId, setSelectedId] = useState(initial);
  return <WorkflowsTab selectedId={selectedId} onSelect={setSelectedId} />;
}

describe("the Workflows tab", () => {
  it("starts empty, lists the matches below what is typed, and opens the one picked", async () => {
    await render(<Workflows initial="" />);

    const box = container.querySelector("#console-pick") as HTMLInputElement;
    expect(box.value).toBe("");
    expect(container.querySelector('[role="listbox"]')).toBeNull();
    expect(container.textContent).not.toContain("Case state");

    const shown = `Patel Ophthalmology | ${WORKFLOWS[0]!.label}`;
    await type(box, "patel 006-1111"); // the customer name and the label are both searched
    const options = [...container.querySelectorAll('[role="option"]')].map((o) => o.textContent);
    expect(options).toEqual([shown]);
    expect(box.getAttribute("aria-activedescendant")).toBe("console-pick-opt-o1");

    await act(async () => {
      container
        .querySelector('[role="option"]')!
        .dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
    });
    await quiet();
    expect(container.querySelector('[role="listbox"]')).toBeNull();
    expect((container.querySelector("#console-pick") as HTMLInputElement).value).toBe(shown);
    expect(container.textContent).toContain("Case state");
    expect(container.textContent).toContain("Provider Solutions");
    expect(container.textContent).toContain("ON SVOC");
    expect(container.textContent).toContain("mock x1"); // a step with a mock says so
    expect(container.textContent).toContain("Application received"); // handoff readiness
  });

  it("asks for the trashed ones too when the box is ticked", async () => {
    await render(<Workflows />);
    await act(async () => {
      (
        container.querySelector('input[type="checkbox"]:not([aria-label])') as HTMLInputElement
      ).click();
    });
    await quiet();
    expect(calls.some((c) => c.url === `${CONSOLE}/cases?trashed=true`)).toBe(true);
  });

  it("offers only the outside events a started step waits for, and shows them in the editor", async () => {
    await render(<Workflows />);
    expect(container.textContent).toContain("okta.user.activated");
    expect(container.textContent).not.toContain("adapters.npi.looked_up"); // the system raises it

    const offer = [...container.querySelectorAll("button")].find((b) =>
      b.textContent?.includes("okta.user.activated"),
    )!;
    await act(async () => offer.click());
    await quiet();
    const editor = field("Event payload") as HTMLTextAreaElement;
    expect(JSON.parse(editor.value)).toMatchObject({
      event_type: "okta.user.activated",
      subject: { onboarding_id: "o1" },
    });

    await press("Fire this payload");
    const sent = posted("/events");
    expect(sent).toHaveLength(1);
    expect(sent[0]!.body).toMatchObject({ event_type: "okta.user.activated" });
  });

  it("limits the offers to the ticked steps", async () => {
    await render(<Workflows />);
    await act(async () =>
      (container.querySelector('[aria-label="Show only S01"]') as HTMLInputElement).click(),
    );
    await quiet();
    expect(container.textContent).toContain("Showing only the 1 selected step");
    expect(container.textContent).not.toContain("okta.user.activated"); // that one is for S02
  });

  it("splits the tasks into the person's queue and the choices a simulated system needs", async () => {
    await render(<Workflows />);
    expect(container.textContent).toContain("User's Queue");
    expect(container.textContent).toContain("Review the opportunity");
    expect(container.textContent).toContain("Needs your choice");
    expect(container.textContent).toContain("HIBCC lookup");
  });

  it("approves a task with the data fields it asks for, and refuses an empty one", async () => {
    await render(<Workflows />);
    const row = [...container.querySelectorAll("div.border-b")].find((d) =>
      d.textContent?.includes("Review the opportunity"),
    )!;
    const approve = [...row.querySelectorAll("button")].find((b) => b.textContent === "Approve")!;
    await act(async () => approve.click());
    expect(row.textContent).toContain("Enter the review note first.");
    expect(posted("/approve")).toHaveLength(0);

    await type(row.querySelector('[aria-label="review note"]')!, "looks fine");
    await act(async () => approve.click());
    await quiet();
    expect(posted("/tasks/t-person/approve")[0]!.body).toMatchObject({
      actor: "test-console",
      values: { review_note: "looks fine" },
    });
    expect(row.textContent).toContain("Approved.");
  });

  it("answers a simulated system's task with the chosen answer and the number it asks for", async () => {
    await render(<Workflows />);
    const row = [...container.querySelectorAll("div.border-b")].find((d) =>
      d.textContent?.includes("HIBCC lookup"),
    )!;
    const answer = [...row.querySelectorAll("button")].find((b) => b.textContent === "Answer")!;
    await act(async () => answer.click());
    expect(row.textContent).toContain("Choose an answer first.");

    await act(async () =>
      [...row.querySelectorAll("button")].find((b) => b.textContent === "HIN issued")!.click(),
    );
    await type(row.querySelector('[aria-label="HIN number"]')!, ""); // the console fills one in
    await act(async () => answer.click());
    expect(row.textContent).toContain("Enter the HIN first.");
    await type(row.querySelector('[aria-label="HIN number"]')!, "H123");
    await act(async () => answer.click());
    await quiet();
    expect(posted("/tasks/t-sim/approve")[0]!.body).toMatchObject({
      answer: "issued",
      identifiers: { hin: "H123" },
    });
  });

  it("wants a reason for an answer that needs one", async () => {
    await render(<Workflows />);
    const row = [...container.querySelectorAll("div.border-b")].find((d) =>
      d.textContent?.includes("HIBCC lookup"),
    )!;
    await act(async () =>
      [...row.querySelectorAll("button")].find((b) => b.textContent === "No HIN")!.click(),
    );
    await act(async () =>
      [...row.querySelectorAll("button")].find((b) => b.textContent === "Answer")!.click(),
    );
    expect(row.textContent).toContain("A reason is required for this answer.");
    expect(posted("/approve")).toHaveLength(0);
  });

  it("uploads a document for an upload task, once a file name is typed", async () => {
    await render(<Workflows />);
    const row = [...container.querySelectorAll("div.border-b")].find((d) =>
      d.textContent?.includes("Upload the W-9"),
    )!;
    const upload = [...row.querySelectorAll("button")].find((b) => b.textContent === "Upload")!;
    await act(async () => upload.click());
    expect(row.textContent).toContain("Type a file name first");
    await type(row.querySelector('[aria-label="File name"]')!, "w9.pdf");
    await act(async () => upload.click());
    await quiet();
    expect(posted("/documents/upload")[0]!.body).toEqual({
      onboarding_id: "o1",
      document_type: "w_9",
      file_name: "w9.pdf",
      actor: "test-console",
    });
    expect(row.textContent).toContain("Uploaded version 1, scan clean.");
  });
});

describe("the Outbox tab", () => {
  it("lists the actions and retries only a dead letter", async () => {
    await render(<OutboxTab selectedId="o1" />);
    expect(calls.some((c) => c.url === `${CONSOLE}/outbox?onboarding_id=o1`)).toBe(true);
    const retries = [...container.querySelectorAll("button")].filter(
      (b) => b.textContent === "Retry",
    );
    expect(retries).toHaveLength(1);
    await act(async () => retries[0]!.click());
    await quiet();
    expect(posted("/outbox/a-dead/retry")).toHaveLength(1);
    expect(container.textContent).toContain("queued again");
  });

  it("moves the active option with the arrow keys, picks with Enter, closes on Escape and blur", async () => {
    await render(<Workflows initial="" />);
    const box = container.querySelector("#console-pick") as HTMLInputElement;
    const key = (k: string) =>
      act(async () => {
        box.dispatchEvent(
          new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true }),
        );
      });
    const listOpen = () => container.querySelector('[role="listbox"]') !== null;

    await type(box, "started"); // both workflows match
    expect(box.getAttribute("aria-activedescendant")).toBe("console-pick-opt-o1");
    await key("ArrowDown");
    expect(box.getAttribute("aria-activedescendant")).toBe("console-pick-opt-o2");
    await key("ArrowUp");
    expect(box.getAttribute("aria-activedescendant")).toBe("console-pick-opt-o1");

    await key("ArrowDown");
    await key("Enter"); // the second option, not the first
    expect(listOpen()).toBe(false);
    expect(box.value).toContain("006-2222");

    await type(box, "started");
    expect(listOpen()).toBe(true);
    await key("Escape");
    expect(listOpen()).toBe(false);

    await type(box, "started");
    expect(listOpen()).toBe(true);
    await act(async () => {
      box.dispatchEvent(new FocusEvent("focusout", { bubbles: true }));
    });
    expect(listOpen()).toBe(false);
  });

  it("is limited to the selected onboarding: it never asks for all of them", async () => {
    await render(<OutboxTab selectedId="o1" />);
    expect(container.querySelector('input[type="checkbox"]')).toBeNull();
    expect(calls.some((c) => c.url === `${CONSOLE}/outbox`)).toBe(false);
    expect(calls.some((c) => c.url.startsWith(`${CONSOLE}/outbox?onboarding_id=o1`))).toBe(true);
  });
});

describe("the Start tab", () => {
  it("fires the start event with the form's values and opens the new onboarding", async () => {
    const started: string[] = [];
    // the customer type is chosen at random: 0.99 picks the last one, independent_pharmacy
    const random = vi.spyOn(Math, "random").mockReturnValue(0.99);
    await render(<StartTab onStarted={(id) => started.push(id)} />);
    random.mockRestore();
    expect(container.textContent).toContain("salesforce.opportunity.secure_voc");

    await ready("Fire start event");
    await press("Fire start event");

    const sent = posted("/events");
    expect(sent).toHaveLength(1);
    expect(sent[0]!.body).toMatchObject({
      event_type: "salesforce.opportunity.secure_voc",
      customer_type: "independent_pharmacy",
      tenant: { name: "Mother Mary 01" },
      contact: { email: "contact@mm01.accolite.com" },
      identifiers: { npi: expect.stringMatching(/^\d{10}$/) },
      accounts: [],
    });
    expect(
      (sent[0]!.body as { tenant: { salesforce_account_id: string } }).tenant.salesforce_account_id,
    ).toBe("001_MOTHER_MARY01");
    expect(started).toEqual(["o2"]);
    expect(container.textContent).toContain("accepted: onboarding created");
  });

  it("does not fire while the name is taken, or when the name check failed", async () => {
    await render(<StartTab onStarted={() => {}} />);
    const name = [...container.querySelectorAll("label")]
      .find((l) => l.textContent?.startsWith("Customer name"))!
      .querySelector("input")!;
    await type(name, "Taken Co");
    await pause(400);
    await quiet();
    expect(container.textContent).toContain("A customer with this name already exists");
    expect(button("Fire start event").disabled).toBe(true);

    await type(name, "Broken Co");
    await pause(400);
    await quiet();
    expect(container.textContent).toContain("Could not check the customer name");
    expect(button("Fire start event").disabled).toBe(true);
    expect(posted("/events")).toHaveLength(0);
    // the server answers for any customer with the name: the client sends the name only
    expect(nameChecks.length).toBeGreaterThan(0);
    expect(nameChecks.every((q) => !q.has("code"))).toBe(true);
  });

  it("refuses to fire without the organization NPI, and says why", async () => {
    await render(<StartTab onStarted={() => {}} />);
    const npi = [...container.querySelectorAll("label")]
      .find((l) => l.textContent?.startsWith("Organization NPI"))!
      .querySelector("input")!;
    await type(npi, "");
    await ready("Fire start event");
    await press("Fire start event");
    expect(container.textContent).toContain("The organization NPI is required");
    expect(posted("/events")).toHaveLength(0);
  });

  it("adds a child site with its own Salesforce id, and sends it as an account", async () => {
    await render(<StartTab onStarted={() => {}} />);
    await press("+ Add a child site");
    const inputs = [...container.querySelectorAll("label")].map((l) => ({
      label: l.textContent ?? "",
      input: l.querySelector("input"),
    }));
    const name = inputs.find((i) => i.label.startsWith("Site name"))!.input!;
    await type(name, "Site A");
    await ready("Fire start event");
    await press("Fire start event");
    const body = posted("/events")[0]!.body as {
      accounts: { key: string; name: string; salesforce_id?: string }[];
    };
    expect(body.accounts.map((a) => a.key)).toEqual(["parent", "site_1"]);
    expect(body.accounts[1]).toMatchObject({ name: "Site A" });
    expect(body.accounts[1]!.salesforce_id).toMatch(/^001[A-Z0-9]{15}$/);
  });

  it("keeps each child site's own row when a site above it is removed", async () => {
    await render(<StartTab onStarted={() => {}} />);
    for (let i = 0; i < 3; i++) await press("+ Add a child site");
    const siteNames = () =>
      [...container.querySelectorAll("label")]
        .filter((l) => l.textContent?.startsWith("Site name"))
        .map((l) => l.querySelector("input")!);
    const [a, b, c] = siteNames();
    await type(a!, "Site A");
    await type(b!, "Site B");
    await type(c!, "Site C");

    const removes = [...container.querySelectorAll("button")].filter(
      (button) => button.textContent === "Remove this site",
    );
    await act(async () => removes[1]!.click());

    // The row of Site C is the same element as before (its focus and notes stay with it), and
    // the row of Site B is gone: the rows were not re-used by position.
    expect(siteNames().map((input) => input.value)).toEqual(["Site A", "Site C"]);
    expect(c!.isConnected).toBe(true);
    expect(b!.isConnected).toBe(false);
  });

  it("shows the whole event in the editor before it is sent", async () => {
    await render(<StartTab onStarted={() => {}} />);
    await press("Show full payload...");
    const shown = JSON.parse((field("Event payload") as HTMLTextAreaElement).value) as Record<
      string,
      unknown
    >;
    expect(shown.event_type).toBe("salesforce.opportunity.secure_voc");
    expect(posted("/events")).toHaveLength(0);
  });
});

// The filter of the steps table: Step 3 of the playback page holds the intake of each external team (S31, S32),
// and every section that lists steps (the queue, the events, the documents) follows the ticked steps.
const STEP = (code: string, name: string) => ({
  code,
  name,
  status: "in_progress",
  run_no: 1,
  waiting_on: [],
  started_at: "2026-01-01T10:00:00Z",
  done_at: null,
  mocks: [],
});
const TASK = (id: string, step: string, title: string) => ({
  ...TASKS[0]!,
  task_id: id,
  step,
  title,
  role: "external.accounts_payable",
  user_type: "external",
});
const INTAKE_CASE = {
  step_instances: [
    STEP("S02", "Invitation"),
    STEP("S03", "Step 3: Customer setup"),
    STEP("S31", "Step 3: Intake, Licensing and compliance"),
    STEP("S32", "Step 3: Intake, Accounts payable"),
    STEP("S41", "Step 4: Credit review"),
  ],
  facts: {
    t_lic_submitted: true,
    d_lic_pending: false,
    d_lic_passed: false,
    d_lic_failed: false,
    t_ap_submitted: false,
    d_ap_pending: false,
    d_ap_passed: false,
    d_ap_failed: false,
  },
  expected_events: [
    {
      ...detail("o1").expected_events[0]!,
      event_type: "portal.customer.signed_in",
      for_steps: ["S02"],
    },
    {
      ...detail("o1").expected_events[0]!,
      event_type: "salesforce.pricing.approved",
      for_steps: ["S41"],
    },
  ],
};
const INTAKE_TASKS = [
  TASK("q-lic", "S31", "Licensing and compliance: upload State pharmacy licence"),
  TASK("q-ap", "S32", "Accounts payable: answer the team's questionnaire"),
  TASK("q-cr", "S41", "Credit review of the customer's data"),
];
const tick = (code: string) =>
  act(async () =>
    (container.querySelector(`[aria-label="Show only ${code}"]`) as HTMLInputElement).click(),
  );

describe("the step filter follows the playback page's steps", () => {
  beforeEach(() => {
    detailOverride = INTAKE_CASE;
    tasksOverride = INTAKE_TASKS;
  });

  it("shows the intake tasks of S31 and S32 when Step 3 is ticked, and ticks them", async () => {
    await render(<Workflows />);
    await tick("S03");
    await quiet();
    const text = container.textContent ?? "";
    expect(text).toContain("Accounts payable: answer the team's questionnaire");
    expect(text).toContain("Licensing and compliance: upload State pharmacy licence");
    expect(text).not.toContain("Credit review of the customer's data"); // Step 4
    for (const code of ["S03", "S31", "S32"]) {
      expect(
        (container.querySelector(`[aria-label="Show only ${code}"]`) as HTMLInputElement).checked,
      ).toBe(true);
    }
    expect(
      (container.querySelector('[aria-label="Show only S41"]') as HTMLInputElement).checked,
    ).toBe(false);
  });

  it("shows only the events of the ticked step in Play an event, and none of the other steps'", async () => {
    await render(<Workflows />);
    expect(container.textContent).toContain("Customer activates"); // no filter: everything
    expect(container.textContent).toContain("Salesforce E04");
    await tick("S03");
    await quiet();
    const text = container.textContent ?? "";
    expect(text).not.toContain("Customer activates"); // an event of Step 2
    expect(text).not.toContain("Salesforce E04"); // an event of Step 4
    expect(text).not.toContain("48 hours pass with no activation");
    await tick("S03"); // unticked: everything again
    await quiet();
    expect(container.textContent).toContain("Customer activates");
  });

  it("lists the document to validate only under its own step", async () => {
    await render(<Workflows />);
    expect(container.querySelector('[data-testid="document-events"]')?.textContent).toContain(
      "State pharmacy licence",
    );
    await tick("S41");
    await quiet();
    expect(container.querySelector('[data-testid="document-events"]')).toBeNull();
    await tick("S41");
    await tick("S03");
    await quiet();
    expect(container.querySelector('[data-testid="document-events"]')?.textContent).toContain(
      "State pharmacy licence",
    );
  });

  it("draws no section that has nothing to show for the ticked step", async () => {
    await render(<Workflows />);
    await tick("S02");
    await quiet();
    const text = container.textContent ?? "";
    expect(text).not.toContain("User's Queue"); // no task of S02 for a person
    expect(text).not.toContain("Scheduled events");
    expect(text).not.toContain("No open task");
  });

  it("draws one box per role in the User's Queue, as the playback page's queue panel", async () => {
    tasksOverride = [
      ...INTAKE_TASKS,
      TASK("q-ap2", "S32", "Accounts payable: upload Voided cheque"),
    ];
    await render(<Workflows />);
    const boxes = [...container.querySelectorAll('[data-testid="role-box"]')];
    expect(boxes).toHaveLength(1); // all three tasks hold the one role of the helper
    expect(boxes[0]!.textContent).toContain("Customer team member (persona role)");
    expect(boxes[0]!.textContent).toContain("(external.accounts_payable), external");
    expect(boxes[0]!.textContent).toContain("a member of the team, assigned automatically");
    expect(boxes[0]!.textContent).toContain("Accounts payable: upload Voided cheque");
  });

  it("does not list a document that passed, or that was not asked for yet, in Play an event", async () => {
    detailOverride = {
      ...INTAKE_CASE,
      facts: { ...INTAKE_CASE.facts, d_lic_passed: true, t_lic_submitted: true },
    };
    await render(<Workflows />);
    // S31's document passed and S32's questionnaire is not answered yet: nothing is left to play
    expect(container.querySelector('[data-testid="document-events"]')).toBeNull();
    expect(container.textContent).not.toContain("All validations pass");
  });

  it("lists each document of an open signing packet under its step, and not once DocuSign confirmed it", async () => {
    tasksOverride = [TASK("q-sign", "S42", "Signer: sign the Credit forms in DocuSign")];
    detailOverride = {
      ...INTAKE_CASE,
      facts: { ...INTAKE_CASE.facts, sg_credit_application_signed: true },
    };
    await render(<Workflows />);
    const rows = container.querySelector('[data-testid="signing-events"]')?.textContent ?? "";
    expect(rows).toContain("Personal guarantee (optional)");
    expect(rows).not.toContain("Credit application"); // confirmed by DocuSign already
    expect(rows).toContain("Signed: DocuSign confirms it");
    await tick("S03"); // another step: the packet is not listed
    await quiet();
    expect(container.querySelector('[data-testid="signing-events"]')).toBeNull();
  });

  it("opens and closes the Case state card from its heading", async () => {
    await render(<Workflows />);
    const heading = [...container.querySelectorAll("button")].find((b) =>
      b.textContent?.includes("Case state"),
    )!;
    expect(heading.getAttribute("aria-expanded")).toBe("true");
    expect(container.textContent).toContain("Provider Solutions");
    await act(async () => heading.click());
    expect(heading.getAttribute("aria-expanded")).toBe("false");
    expect(container.textContent).not.toContain("Provider Solutions");
    await act(async () => heading.click());
    expect(container.textContent).toContain("Provider Solutions");
  });
});
