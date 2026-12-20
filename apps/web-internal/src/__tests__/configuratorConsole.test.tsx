import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ConfiguratorTab } from "../components/console/ConfiguratorTab";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The Configurator Engine tab: the real components and the real calls, fetch replaced by a fake of
// the runner's /configurator routes as bff-internal's `/wfr` proxy shows them.
const CFG = "/wfr/configurator";
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const WORKFLOWS = [
  {
    workflow_id: "w1",
    workflow_key: "onboarding_v2",
    name: "Onboarding",
    scope: "global",
    versions: [
      {
        version_id: "v-draft",
        version_no: 2,
        status: "draft",
        published_at: null,
        is_current: false,
      },
      {
        version_id: "v-pub",
        version_no: 1,
        status: "published",
        published_at: "2026-01-01T00:00:00Z",
        is_current: true,
      },
    ],
  },
];

const version = (id: string, status: string) => ({
  version_id: id,
  workflow_key: "onboarding_v2",
  name: "Onboarding",
  version_no: id === "v-draft" ? 2 : 1,
  status,
  approved_at: null,
  editable: status === "draft",
  steps: [
    {
      id: "s1",
      code: "S01",
      step_key: "on_svoc",
      name: "ON SVOC",
      scope: "case",
      who: ["sales", "mdm.specialist"],
      done_when: { fact: "step1_done" },
      enabled: true,
      group_label: "Step 1",
      position: 1,
      description: "Starts the case",
      documents: [{ type: "w_9" }],
      dependencies: [
        {
          id: "d1",
          label: "The onboarding exists",
          condition: { fact: "onboarding_exists" },
          is_material: false,
          position: 1,
        },
      ],
      actions: [
        {
          id: "a1",
          position: 1,
          fires_when: "on_start",
          action_type: "create_task",
          adapter_operation: null,
          template: null,
          audience: null,
          params: { role: "sales", user_type: "internal", title: "Review" },
        },
      ],
    },
    {
      id: "s2",
      code: "S02",
      step_key: "invitation",
      name: "Invitation",
      scope: "case",
      who: ["system"],
      done_when: { fact: "step2_done" },
      enabled: true,
      group_label: "Step 2",
      position: 2,
      description: null,
      documents: null,
      dependencies: [],
      actions: [],
    },
  ],
  facts: [
    {
      id: "f1",
      fact_key: "step1_done",
      label: "Step 1 done",
      scope: "case",
      expression: { event_seen: "sales.released" },
      rule: null,
      description: "Sales released",
    },
    {
      id: "f2",
      fact_key: "credit_green",
      label: "Credit green",
      scope: "case",
      expression: { event_seen: "credit.green" },
      rule: "credit_rule",
      description: null,
    },
  ],
  milestones: [
    {
      id: "m1",
      function_key: "credit",
      function_label: "Credit",
      function_position: 1,
      position: 1,
      milestone_key: "application",
      label: "Application received",
      fact_key: "step1_done",
    },
    {
      id: "m2",
      function_key: "credit",
      function_label: "Credit",
      function_position: 1,
      position: 2,
      milestone_key: "decision",
      label: "Decision made",
      fact_key: "credit_green",
    },
  ],
});

interface Call {
  method: string;
  url: string;
  body: unknown;
}
let calls: Call[];
let container: HTMLDivElement;
let root: Root;
let listAnswer: () => Response;
let patchAnswer: (url: string) => Response;
let validation: { valid: boolean; problems: string[] };
let draftStatus: string;
let draftAnswer: (() => Response) | undefined;

const fetchFake = vi.fn(async (url: string, init?: RequestInit) => {
  const method = init?.method ?? "GET";
  const body = init?.body ? JSON.parse(String(init.body)) : undefined;
  calls.push({ method, url, body });
  if (url === `${CFG}/workflows` && method === "GET") return listAnswer();
  if (url === `${CFG}/versions/v-draft` && method === "GET")
    return json(200, version("v-draft", draftStatus));
  if (url === `${CFG}/versions/v-pub` && method === "GET") {
    return json(200, version("v-pub", "published"));
  }
  if (url === `${CFG}/workflows/onboarding_v2/draft` && draftAnswer) return draftAnswer();
  if (url === `${CFG}/workflows/onboarding_v2/draft`) {
    return json(200, { version_id: "v-draft", version_no: 2, created: true });
  }
  if (url === `${CFG}/versions/v-draft/validate`) return json(200, validation);
  if (url === `${CFG}/versions/v-draft/approve`) {
    draftStatus = "approved";
    return json(200, { version_id: "v-draft", status: "approved" });
  }
  if (url === `${CFG}/versions/v-draft/publish`) {
    draftStatus = "published";
    return json(200, { version_id: "v-draft", status: "published" });
  }
  if (url === `${CFG}/versions/v-draft/milestones` && method === "POST") {
    return json(201, { id: "m3", changed: ["created"] });
  }
  if (method === "PATCH" || method === "DELETE") return patchAnswer(url);
  return json(404, { error: { message: `no fake for ${method} ${url}` } });
});

beforeEach(() => {
  calls = [];
  listAnswer = () => json(200, WORKFLOWS);
  patchAnswer = () => json(200, { id: "x", changed: ["name"] });
  validation = { valid: true, problems: [] };
  draftStatus = "draft";
  draftAnswer = undefined;
  vi.stubGlobal("fetch", fetchFake);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  fetchFake.mockClear();
  vi.unstubAllGlobals();
});

const pause = (ms: number) => act(async () => void (await new Promise((r) => setTimeout(r, ms))));
async function quiet() {
  for (let i = 0; i < 8; i++) await pause(10);
}

async function render() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={qc}>
        <ConfiguratorTab />
      </QueryClientProvider>,
    );
  });
  await quiet();
}

const button = (label: string) =>
  [...container.querySelectorAll("button")].find((b) => b.textContent?.trim() === label)!;
const link = (label: string) =>
  [...container.querySelectorAll("button")].find((b) => b.textContent === label)!;
/** The control inside the <label> whose caption starts with the text. */
function byLabel(text: string): HTMLInputElement & HTMLTextAreaElement & HTMLSelectElement {
  const label = [...container.querySelectorAll("label")].find((l) =>
    (l.textContent ?? "").trim().startsWith(text),
  );
  return label?.querySelector("input, textarea, select") as never;
}
const byAria = (name: string) =>
  container.querySelector(`[aria-label="${name}"]`) as HTMLInputElement & HTMLSelectElement;

async function press(el: HTMLElement) {
  await act(async () => {
    el.click();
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

const sent = (method: string, suffix: string) =>
  calls.filter((c) => c.method === method && c.url.endsWith(suffix));

describe("the Configurator Engine tab", () => {
  it("lists every version, opens the first and says a draft can be edited", async () => {
    await render();

    const options = [...container.querySelectorAll("select option")].map((o) => o.textContent);
    expect(options).toEqual(["onboarding_v2 v2 (draft)", "onboarding_v2 v1 (published, current)"]);
    expect(container.textContent).toContain("onboarding_v2 version 2");
    expect(container.textContent).toContain("you can edit it");
    expect(container.textContent).toContain("Steps (2)");
    expect(container.textContent).toContain("Facts (2)");
    expect(container.textContent).toContain("Handoff milestones (2)");
    expect(button("Approve").disabled).toBe(false);
    expect(button("Publish").disabled).toBe(true);
  });

  it("shows a published version read only, with every control off", async () => {
    await render();
    const select = container.querySelector("select") as HTMLSelectElement;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!.call(
        select,
        "v-pub",
      );
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await quiet();

    expect(container.textContent).toContain("Read only");
    expect(button("Approve").disabled).toBe(true);
    expect(button("Publish").disabled).toBe(true);
    await press(link("S01"));
    expect(byLabel("Name").disabled).toBe(true);
    expect(button("Save step").disabled).toBe(true);
    expect(button("Save dependency").disabled).toBe(true);
    expect(button("Save action").disabled).toBe(true);
  });

  it("saves a step with exactly the fields the engine lets a draft change", async () => {
    await render();
    await press(link("S01"));
    await type(byLabel("Name"), "ON SVOC (edited)");
    await type(byLabel("Who does the work"), "sales, onboarding.team_lead");
    await press(button("Save step"));

    const [patch] = sent("PATCH", "/steps/s1");
    expect(patch?.body).toEqual({
      name: "ON SVOC (edited)",
      who: ["sales", "onboarding.team_lead"],
      position: 1,
      enabled: true,
      done_when: { fact: "step1_done" },
      documents: [{ type: "w_9" }],
      description: "Starts the case",
    });
    expect(container.textContent).toContain("Saved.");
  });

  it("refuses text that is not JSON, without calling the engine", async () => {
    await render();
    await press(link("S01"));
    await type(byLabel("Done when"), "{ not json");
    await press(button("Save step"));

    expect(sent("PATCH", "/steps/s1")).toHaveLength(0);
    expect(container.textContent).toContain("Done when or Documents is not valid JSON.");
  });

  it("shows the engine's refusal next to the button that caused it", async () => {
    patchAnswer = () => json(409, { error: { message: "The condition names an unknown fact" } });
    await render();
    await press(link("S01"));
    await press(button("Save dependency"));

    expect(container.textContent).toContain("HTTP 409 The condition names an unknown fact");
    expect(sent("PATCH", "/dependencies/d1")[0]?.body).toEqual({
      label: "The onboarding exists",
      is_material: false,
      condition: { fact: "onboarding_exists" },
    });
  });

  it("saves an action's timing and parameters", async () => {
    await render();
    await press(link("S01"));
    // the step's position is the first number box, the action's the next
    await type(container.querySelectorAll<HTMLInputElement>('input[type="number"]')[1]!, "2");
    await press(button("Save action"));

    const [patch] = sent("PATCH", "/actions/a1");
    expect(patch?.body).toMatchObject({
      fires_when: "on_start",
      position: 2,
      params: { role: "sales", user_type: "internal", title: "Review" },
    });
  });

  it("filters the facts and saves one", async () => {
    await render();
    await press(button("Facts (2)"));
    await type(byAria("Filter facts"), "credit");
    expect(container.textContent).toContain("credit_green");
    expect(container.textContent).not.toContain("step1_done");
    await press(link("credit_green"));
    expect(container.textContent).toContain("credit_rule");
    await type(byLabel("Label"), "Credit is green");
    await press(button("Save fact"));

    expect(sent("PATCH", "/facts/f2")[0]?.body).toEqual({
      label: "Credit is green",
      expression: { event_seen: "credit.green" },
      description: "",
    });
  });

  it("edits, renames, removes and adds handoff milestones", async () => {
    await render();
    await press(button("Handoff milestones (2)"));

    const labels = container.querySelectorAll('[aria-label="Milestone"]');
    await type(labels[0] as HTMLInputElement, "Application complete");
    await press(button("Save"));
    expect(sent("PATCH", "/milestones/m1")[0]?.body).toEqual({
      label: "Application complete",
      position: 1,
      fact_key: "step1_done",
    });

    await type(byLabel("Function name"), "Credit review");
    await press(button("Rename"));
    expect(sent("PATCH", "/milestones/m1").at(-1)?.body).toEqual({
      function_label: "Credit review",
    });
    expect(sent("PATCH", "/milestones/m2").at(-1)?.body).toEqual({
      function_label: "Credit review",
    });

    // Remove asks first (a dialog of the console, not window.confirm); Cancel deletes nothing.
    await press(button("Remove"));
    expect(container.querySelector("dialog")?.textContent).toContain("Remove this milestone?");
    await press(button("Cancel"));
    expect(sent("DELETE", "/milestones/m1")).toHaveLength(0);
    expect(container.querySelector("dialog")).toBeNull();
    await press(button("Remove"));
    await press(button("Remove milestone"));
    expect(sent("DELETE", "/milestones/m1")).toHaveLength(1);
    expect(container.querySelector("dialog")).toBeNull();

    await type(byAria("Function key"), "mdm");
    await type(byAria("New order"), "1");
    await type(byAria("Milestone key"), "account");
    await type(byAria("Milestone label"), "Account created");
    await press(button("Add"));
    expect(sent("POST", "/versions/v-draft/milestones")[0]?.body).toEqual({
      function_key: "mdm",
      function_label: "mdm",
      position: 1,
      milestone_key: "account",
      label: "Account created",
      fact_key: "step1_done",
    });
  });

  it("creates or opens a draft and selects it", async () => {
    await render();
    await press(button("Create / open draft"));

    expect(sent("POST", "/workflows/onboarding_v2/draft")).toHaveLength(1);
    expect(container.textContent).toContain("Draft v2 created from the newest version.");
  });

  it("says a draft already in review blocks a new one", async () => {
    draftAnswer = () => json(409, { detail: { code: "draft_in_review", message: "x" } });
    await render();
    await press(button("Create / open draft"));

    expect(container.textContent).toContain("already has a version in review");
  });

  it("validates and approves a draft", async () => {
    validation = { valid: false, problems: ["S02: unknown fact x", "S03: no done_when"] };
    await render();

    await press(button("Validate"));
    expect(container.textContent).toContain("S02: unknown fact x | S03: no done_when");

    await press(button("Approve"));
    expect(sent("POST", "/versions/v-draft/approve")).toHaveLength(1);
    expect(container.textContent).toContain("Approved");

    validation = { valid: true, problems: [] };
    await press(button("Validate"));
    expect(container.textContent).toContain("Valid: the controller can read this version.");
  });

  it("publishes an approved version only after the person agrees", async () => {
    await render();
    expect(button("Publish").disabled).toBe(true);
    await press(button("Approve"));
    expect(button("Approve").disabled).toBe(true);
    expect(button("Publish").disabled).toBe(false);

    await press(button("Publish"));
    expect(container.querySelector("dialog")?.textContent).toContain("Publish this version?");
    await press(button("Cancel"));
    expect(sent("POST", "/versions/v-draft/publish")).toHaveLength(0);

    await press(button("Publish"));
    await press(button("Publish version"));
    expect(sent("POST", "/versions/v-draft/publish")).toHaveLength(1);
    expect(container.textContent).toContain("Published and current.");
  });

  it("says so, and does not crash, for staff without configurator access", async () => {
    listAnswer = () => json(403, { error: { message: "forbidden" } });
    await render();

    expect(container.textContent).toContain("configurator.access");
    expect(container.querySelector("select")).toBeNull();
  });

  it("says the configurator is off where the proxy answers 404", async () => {
    listAnswer = () => json(404, { detail: "Not found" });
    await render();

    expect(container.textContent).toContain("not enabled in this environment");
  });
});
