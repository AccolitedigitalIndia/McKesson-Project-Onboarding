import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  isRefused,
  useAddMilestone,
  useCfgPatch,
  useCfgWorkflows,
  useDeleteMilestone,
  useMakeDraft,
  useMoveVersion,
  useValidateVersion,
} from "../wfConsoleApi";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The configurator's calls: the same hooks the tab uses, fetch replaced by a fake of the proxy.
let container: HTMLDivElement;
let root: Root;
let calls: { method: string; url: string; body: unknown; credentials: unknown }[];
let answer: () => Response;

type Hooks = {
  list: ReturnType<typeof useCfgWorkflows>;
  draft: ReturnType<typeof useMakeDraft>;
  validate: ReturnType<typeof useValidateVersion>;
  approve: ReturnType<typeof useMoveVersion>;
  publish: ReturnType<typeof useMoveVersion>;
  step: ReturnType<typeof useCfgPatch>;
  add: ReturnType<typeof useAddMilestone>;
  remove: ReturnType<typeof useDeleteMilestone>;
};
let hooks: Hooks;

function Probe() {
  hooks = {
    list: useCfgWorkflows(),
    draft: useMakeDraft(),
    validate: useValidateVersion(),
    approve: useMoveVersion("approve"),
    publish: useMoveVersion("publish"),
    step: useCfgPatch("step"),
    add: useAddMilestone(),
    remove: useDeleteMilestone(),
  };
  return null;
}

beforeEach(async () => {
  calls = [];
  answer = () => new Response(JSON.stringify([]), { status: 200 });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({
        method: init?.method ?? "GET",
        url,
        body: init?.body ? JSON.parse(String(init.body)) : undefined,
        credentials: init?.credentials,
      });
      return answer();
    }),
  );
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <Probe />
      </QueryClientProvider>,
    );
  });
  await act(async () => void (await new Promise((r) => setTimeout(r, 20))));
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

const BASE = "/wfr/configurator";

describe("the configurator's calls", () => {
  it("reads the workflow list with the session cookie and nothing else", () => {
    expect(calls[0]).toEqual({
      method: "GET",
      url: `${BASE}/workflows`,
      body: undefined,
      credentials: "include",
    });
  });

  it("creates a draft by workflow key, validates, approves and publishes by version id", async () => {
    answer = () =>
      new Response(
        JSON.stringify({
          version_id: "v1",
          version_no: 2,
          created: true,
          valid: true,
          problems: [],
        }),
      );
    await act(async () => void (await hooks.draft.mutateAsync("onboarding_v2")));
    await act(async () => void (await hooks.validate.mutateAsync("v 1")));
    answer = () => new Response(JSON.stringify({ version_id: "v1", status: "approved" }));
    await act(async () => void (await hooks.approve.mutateAsync("v1")));
    await act(async () => void (await hooks.publish.mutateAsync("v1")));

    const posts = calls.filter((c) => c.method === "POST").map((c) => c.url);
    expect(posts).toEqual([
      `${BASE}/workflows/onboarding_v2/draft`,
      `${BASE}/versions/v%201/validate`,
      `${BASE}/versions/v1/approve`,
      `${BASE}/versions/v1/publish`,
    ]);
  });

  it("patches, adds and deletes rows with the right method and body", async () => {
    answer = () => new Response(JSON.stringify({ id: "x", changed: ["name"] }));
    await act(async () => void (await hooks.step.mutateAsync({ id: "s1", body: { name: "N" } })));
    await act(
      async () =>
        void (await hooks.add.mutateAsync({ versionId: "v1", body: { milestone_key: "k" } })),
    );
    await act(async () => void (await hooks.remove.mutateAsync("m1")));

    const sent = calls.filter((c) => c.method !== "GET");
    expect(sent.map((c) => [c.method, c.url, c.body])).toEqual([
      ["PATCH", `${BASE}/steps/s1`, { name: "N" }],
      ["POST", `${BASE}/versions/v1/milestones`, { milestone_key: "k" }],
      ["DELETE", `${BASE}/milestones/m1`, undefined],
    ]);
  });

  it("tells a refusal (403) from a switched-off console (404)", async () => {
    answer = () =>
      new Response(JSON.stringify({ error: { message: "forbidden" } }), { status: 403 });
    await act(async () => {
      await hooks.draft.mutateAsync("onboarding_v2").catch(() => undefined);
    });
    // the mutation's error state reaches the hook on the next tick
    await act(async () => void (await new Promise((r) => setTimeout(r, 20))));
    expect(isRefused(hooks.draft.error)).toBe(true);
    expect(hooks.draft.error?.message).toBe("forbidden");
    expect(isRefused(new Error("x"))).toBe(false);
  });
});
