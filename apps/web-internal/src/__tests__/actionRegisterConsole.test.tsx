import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ActionRegisterTab } from "../components/console/ActionRegisterTab";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The Action Register tab: the real component and the real calls, fetch replaced by a fake of the
// runner as bff-internal's proxy shows it.
const BASE = "/wfr";
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const action = (over: Record<string, unknown>) => ({
  action_id: "a1",
  description: "",
  error: null,
  step: "S01",
  action_type: "create_task",
  what: "Review the opportunity",
  goes_to: "sales",
  status: "done",
  progress: "task created",
  mock: null,
  created_at: "2026-01-01T10:00:00Z",
  ...over,
});

let queued: unknown[];
const detail = () => ({
  onboarding_id: "o1",
  opportunity_id: "006-1111",
  tenant_code: "T1",
  status: "in_progress",
  owning_tenant: "Provider Solutions",
  started_at: "2026-01-01T10:00:00Z",
  customer_type: "gpo",
  workflow: "onboarding_v2",
  version_no: 1,
  snapshot_sha256: "abc",
  snapshot_ok: true,
  step_instances: [],
  actions_queued: queued,
  steps: [],
  facts: {},
  expected_events: [],
  required_documents: [],
  scheduled_events: [],
});

let calls: { method: string; url: string }[];
let container: HTMLDivElement;
let root: Root;

const fetchFake = vi.fn(async (url: string, init?: RequestInit) => {
  const method = init?.method ?? "GET";
  calls.push({ method, url });
  if (url === `${BASE}/cases/o1`) return json(200, detail());
  if (url === `${BASE}/outbox/a-dead/retry`) return json(200, {});
  return json(404, { error: { message: `no fake for ${method} ${url}` } });
});

beforeEach(() => {
  calls = [];
  queued = [];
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

async function render(onboardingId: string, selected: string[] = []) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={qc}>
        <ActionRegisterTab onboardingId={onboardingId} selected={new Set(selected)} />
      </QueryClientProvider>,
    );
  });
  for (let i = 0; i < 6; i++)
    await act(async () => void (await new Promise((r) => setTimeout(r, 10))));
}

const rows = () => [...container.querySelectorAll("tbody tr")];

describe("the Action Register tab", () => {
  it("asks for a workflow first, and calls nothing", async () => {
    await render("");
    expect(container.textContent).toContain("Pick a workflow in the Workflows tab.");
    expect(calls).toHaveLength(0);
  });

  it("says when no action exists yet", async () => {
    await render("o1");
    expect(container.textContent).toContain("No action has been created yet.");
  });

  it("lists each action with its step, target and progress, and marks the mocks", async () => {
    queued = [
      action({ action_id: "a1" }),
      action({
        action_id: "a2",
        step: "S02",
        action_type: "call_adapter",
        what: "lexisnexis.lookup",
        goes_to: "lexisnexis",
        progress: "waiting",
        status: "pending",
        mock: "simulated",
      }),
    ];
    await render("o1");

    expect(rows()).toHaveLength(2);
    expect(rows()[1]?.textContent).toContain("lexisnexis.lookup");
    expect(rows()[1]?.textContent).toContain("waiting");
    expect(rows()[1]?.className).toContain("bg-red-100");
    expect(rows()[0]?.className).not.toContain("bg-red-100");
    expect(container.textContent).toContain("Light red rows involve a mock.");
  });

  it("shows only the actions of the selected steps", async () => {
    queued = [action({ action_id: "a1", step: "S01" }), action({ action_id: "a2", step: "S02" })];
    await render("o1", ["S02"]);
    expect(rows()).toHaveLength(1);

    await render("o1", ["S09"]);
    expect(container.textContent).toContain("No action for the selected steps.");
  });

  it("retries a dead-lettered action and only that one", async () => {
    queued = [
      action({
        action_id: "a-dead",
        status: "dead_letter",
        progress: "failed",
        error: "timeout",
        mock: "simulated",
      }),
      action({ action_id: "a-ok" }),
    ];
    await render("o1");

    expect(rows()[0]?.textContent).toContain("failed");
    // the error is an icon that opens a popup with the text
    const icon = rows()[0]?.querySelector('button[aria-label="Show the error"]') as HTMLElement;
    expect(icon).not.toBeNull();
    await act(async () => icon.click());
    expect(document.body.textContent).toContain("timeout");
    const retries = [...container.querySelectorAll("button")].filter(
      (b) => b.textContent === "Retry",
    );
    expect(retries).toHaveLength(1);
    await act(async () => {
      retries[0]!.click();
    });
    await act(async () => void (await new Promise((r) => setTimeout(r, 20))));

    expect(calls.filter((c) => c.method === "POST").map((c) => c.url)).toEqual([
      `${BASE}/outbox/a-dead/retry`,
    ]);
    expect(container.textContent).toContain("queued again");
  });
});
