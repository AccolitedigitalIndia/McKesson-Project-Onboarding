import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { PayloadEditorDialog } from "../components/console/PayloadEditorDialog";
import { WorkflowDetailView } from "../components/console/WorkflowDetailView";
import { cancelCasePayload, hinSample, lookupAnswerSample } from "../lib/consolePayloads";
import {
  ConsoleError,
  REFRESH_AGAIN_MS,
  cancelRefreshSoon,
  isSalesforceIdFree,
  refreshSoon,
  setConsoleOpen,
  useApproveTask,
  useTrashCase,
} from "../lib/wfConsoleApi";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// Review fixes of the Workflow Test Console: the payload editor, refused calls, a case that is
// gone, a failed duplicate check and the refresh timer.
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

let container: HTMLDivElement;
let root: Root;
let qc: QueryClient;
let answer: { status: number; body: unknown };
const calls: { method: string; url: string; body: unknown }[] = [];

const fetchFake = vi.fn(async (url: string, init?: RequestInit) => {
  calls.push({
    method: init?.method ?? "GET",
    url,
    body: init?.body ? JSON.parse(String(init.body)) : undefined,
  });
  return json(answer.status, answer.body);
});

beforeEach(() => {
  calls.length = 0;
  answer = {
    status: 202,
    body: { inbox_uid: "i1", status: "accepted", onboarding_case_uid: "o1", started: false },
  };
  vi.stubGlobal("fetch", fetchFake);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
});

afterEach(() => {
  cancelRefreshSoon(qc);
  act(() => root.unmount());
  container.remove();
  fetchFake.mockClear();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const pause = (ms: number) => act(async () => void (await new Promise((r) => setTimeout(r, ms))));
const quiet = async () => {
  for (let i = 0; i < 6; i++) await pause(10);
};
const button = (label: string) =>
  [...container.querySelectorAll("button")].find((b) => b.textContent?.trim() === label)!;
const editor = () => container.querySelector('[aria-label="Event payload"]') as HTMLTextAreaElement;

async function type(el: HTMLTextAreaElement, text: string) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(el, text);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

const withClient = (node: React.ReactNode) => (
  <QueryClientProvider client={qc}>{node}</QueryClientProvider>
);

function Harness({ onClose, onSent }: { onClose: () => void; onSent?: () => void }) {
  return (
    <PayloadEditorDialog
      open
      title="t"
      payload={{ event_type: "x.y", dedupe_key: "test-console:first", subject: { id: "o1" } }}
      onClose={onClose}
      onSent={onSent}
    />
  );
}

describe("the payload editor", () => {
  it("disables firing while the JSON is invalid, and says so", async () => {
    await act(async () => root.render(withClient(<Harness onClose={() => {}} />)));
    await type(editor(), "{ not json");

    expect(button("Fire this payload").disabled).toBe(true);
    expect(container.textContent).toContain("Not valid JSON");
  });

  it("says it is staff only and acts on the onboarding id written in it", async () => {
    await act(async () => root.render(withClient(<Harness onClose={() => {}} />)));
    expect(container.textContent).toContain("Staff only");
    expect(container.textContent).toContain("onboarding id");
  });

  it("keeps the first payload across re-renders, so Reset brings back the same dedupe key", async () => {
    const closed = vi.fn();
    const render = (payload: object) =>
      act(async () =>
        root.render(
          withClient(<PayloadEditorDialog open title="t" payload={payload} onClose={closed} />),
        ),
      );
    await render({ event_type: "x.y", dedupe_key: "test-console:first" });
    await type(editor(), '{"edited": true}');
    // The opener re-renders with a freshly built payload (another random key).
    await render({ event_type: "x.y", dedupe_key: "test-console:second" });
    await act(async () => button("Reset").click());

    expect(JSON.parse(editor().value)).toEqual({
      event_type: "x.y",
      dedupe_key: "test-console:first",
    });
  });

  it("closes after the event is accepted and tells the opener", async () => {
    const closed = vi.fn();
    const sent = vi.fn();
    await act(async () => root.render(withClient(<Harness onClose={closed} onSent={sent} />)));
    await act(async () => button("Fire this payload").click());
    await quiet();

    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
    expect(sent).toHaveBeenCalledTimes(1);
    expect(closed).toHaveBeenCalledTimes(1);
  });

  it("stays open after a refused send and sends the same dedupe key again", async () => {
    answer = { status: 500, body: { error: { message: "boom" } } };
    const closed = vi.fn();
    await act(async () => root.render(withClient(<Harness onClose={closed} />)));
    await act(async () => button("Fire this payload").click());
    await quiet();
    await act(async () => button("Fire this payload").click());
    await quiet();

    expect(closed).not.toHaveBeenCalled();
    expect(container.textContent).toContain("boom");
    const keys = calls
      .filter((c) => c.method === "POST")
      .map((c) => (c.body as { dedupe_key: string }).dedupe_key);
    expect(keys).toEqual(["test-console:first", "test-console:first"]);
  });

  it("after a refused (4xx) send keeps the dedupe key even if the text is edited", async () => {
    answer = { status: 422, body: { error: { message: "bad" } } };
    await act(async () => root.render(withClient(<Harness onClose={() => {}} />)));
    await act(async () => button("Fire this payload").click());
    await quiet();
    await type(
      editor(),
      '{"event_type":"x.y","dedupe_key":"test-console:first","subject":{"id":"o2"}}',
    );
    await act(async () => button("Fire this payload").click());
    await quiet();

    const keys = calls
      .filter((c) => c.method === "POST")
      .map((c) => (c.body as { dedupe_key: string }).dedupe_key);
    expect(keys).toEqual(["test-console:first", "test-console:first"]);
  });

  it("after a send of unknown outcome says so, and an edited resend gets a new dedupe key", async () => {
    fetchFake.mockImplementationOnce(async () => {
      throw new TypeError("network down");
    });
    const closed = vi.fn();
    await act(async () => root.render(withClient(<Harness onClose={closed} />)));
    await act(async () => button("Fire this payload").click());
    await quiet();

    expect(container.textContent).toContain("may already have accepted");
    expect(closed).not.toHaveBeenCalled();

    // Resent as it is: the same key (the runner drops the duplicate).
    answer = { status: 500, body: { error: { message: "still down" } } };
    await act(async () => button("Fire this payload").click());
    await quiet();
    // Edited: a different event, a new key.
    await type(
      editor(),
      '{"event_type":"x.y","dedupe_key":"test-console:first","subject":{"id":"o2"}}',
    );
    await act(async () => button("Fire this payload").click());
    await quiet();

    const keys = calls
      .filter((c) => c.method === "POST")
      .map((c) => (c.body as { dedupe_key: string } | undefined)?.dedupe_key);
    // The first (failed) call threw before it was recorded: these are the resend and the edit.
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe("test-console:first");
    expect(keys[1]).toMatch(/^test-console:/);
    expect(keys[1]).not.toBe("test-console:first");
  });

  it("does not show a failure of the opener's handler as a failed send", async () => {
    const closed = vi.fn();
    const sent = vi.fn(() => {
      throw new Error("handler broke");
    });
    await act(async () => root.render(withClient(<Harness onClose={closed} onSent={sent} />)));
    await act(async () => button("Fire this payload").click());
    await quiet();

    expect(sent).toHaveBeenCalledTimes(1);
    expect(container.textContent).not.toContain("handler broke");
    expect(closed).toHaveBeenCalledTimes(1);
  });

  it("cannot be closed while a send is pending", async () => {
    let release: () => void = () => {};
    fetchFake.mockImplementationOnce(
      () =>
        new Promise<Response>((resolve) => {
          release = () => resolve(json(202, answer.body));
        }),
    );
    const closed = vi.fn();
    await act(async () => root.render(withClient(<Harness onClose={closed} />)));
    await act(async () => button("Fire this payload").click());

    expect(button("Close").disabled).toBe(true);
    await act(async () => button("Close").click());
    expect(closed).not.toHaveBeenCalled();

    await act(async () => release());
    await quiet();
    expect(closed).toHaveBeenCalledTimes(1);
  });
});

describe("a case that is gone", () => {
  it("says so instead of a raw Not Found, and tells the page to clear its choice", async () => {
    answer = { status: 404, body: { detail: "Not Found" } };
    const gone = vi.fn();
    await act(async () =>
      root.render(withClient(<WorkflowDetailView onboardingId="o9" onGone={gone} />)),
    );
    await quiet();

    expect(container.textContent).toContain("This onboarding is no longer available");
    expect(container.textContent).not.toContain("Not Found");
    expect(gone).toHaveBeenCalled();
  });

  it("asks once for the case, a refused call is not retried", async () => {
    answer = { status: 500, body: { error: { message: "down" } } };
    const loud = new QueryClient(); // the library default would retry three times
    await act(async () =>
      root.render(
        <QueryClientProvider client={loud}>
          <WorkflowDetailView onboardingId="o9" />
        </QueryClientProvider>,
      ),
    );
    await quiet();

    expect(calls.filter((c) => c.url.endsWith("/cases/o9"))).toHaveLength(1);
  });
});

describe("refused calls on a mutation", () => {
  function Probe({ kind }: { kind: "approve" | "trash" }) {
    const approve = useApproveTask();
    const trash = useTrashCase("trash");
    const m = kind === "approve" ? approve : trash;
    return (
      <>
        <button
          type="button"
          onClick={() =>
            kind === "approve" ? approve.mutate({ taskId: "t1" }) : trash.mutate("o1")
          }
        >
          go
        </button>
        <span id="status">
          {m.error instanceof ConsoleError ? `${m.error.status}:${m.error.message}` : ""}
        </span>
      </>
    );
  }

  it.each([
    [401, "Unauthorized"],
    [403, "Forbidden"],
    [404, "Not Found"],
  ])("keeps the %i status on the error of a mutation", async (status, message) => {
    answer = { status, body: { error: { message } } };
    for (const kind of ["approve", "trash"] as const) {
      await act(async () => root.render(withClient(<Probe kind={kind} />)));
      await act(async () => button("go").click());
      await quiet();
      expect(container.querySelector("#status")!.textContent).toBe(`${status}:${message}`);
    }
  });

  it("sends the same fixed actor on an approval, never one from the page", async () => {
    await act(async () => root.render(withClient(<Probe kind="approve" />)));
    await act(async () => button("go").click());
    await quiet();
    const body = calls.find((c) => c.url.endsWith("/approve"))!.body as { actor: string };
    expect(body.actor).toBe("test-console");
  });
});

describe("the duplicate check", () => {
  it("is not 'free' when the check itself fails", async () => {
    answer = { status: 500, body: { error: { message: "down" } } };
    expect(await isSalesforceIdFree("001ABC")).toBe(false);
  });

  it("lets an ended session (401) through instead of calling the id taken", async () => {
    answer = { status: 401, body: { error: { message: "no session" } } };
    await expect(isSalesforceIdFree("001ABC")).rejects.toMatchObject({ status: 401 });
  });

  it("is free only when the runner says the id is new", async () => {
    answer = { status: 200, body: { id: "001A", kind: "new", onboardings: 0 } };
    expect(await isSalesforceIdFree("001A")).toBe(true);
    answer = { status: 200, body: { id: "001A", kind: "customer", name: "X", onboardings: 1 } };
    expect(await isSalesforceIdFree("001A")).toBe(false);
  });
});

describe("the second refresh", () => {
  const fakeClient = () => {
    const invalidate = vi.fn();
    return { invalidate, client: { invalidateQueries: invalidate } as unknown as QueryClient };
  };

  it("runs once after the delay, and not at all once cancelled", () => {
    vi.useFakeTimers();
    const { invalidate, client } = fakeClient();

    refreshSoon(client);
    expect(invalidate).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(REFRESH_AGAIN_MS);
    expect(invalidate).toHaveBeenCalledTimes(2);

    refreshSoon(client);
    cancelRefreshSoon(client);
    vi.advanceTimersByTime(REFRESH_AGAIN_MS * 2);
    expect(invalidate).toHaveBeenCalledTimes(3);
  });

  it("arms no second refresh once the page is closed (a send that ends after the close)", () => {
    vi.useFakeTimers();
    const { invalidate, client } = fakeClient();
    setConsoleOpen(client, false);
    refreshSoon(client);
    vi.advanceTimersByTime(REFRESH_AGAIN_MS * 2);
    expect(invalidate).toHaveBeenCalledTimes(1);

    setConsoleOpen(client, true);
    refreshSoon(client);
    vi.advanceTimersByTime(REFRESH_AGAIN_MS);
    expect(invalidate).toHaveBeenCalledTimes(3);
  });

  it("keeps one pending timer when called twice in a row", () => {
    vi.useFakeTimers();
    const { invalidate, client } = fakeClient();
    refreshSoon(client);
    refreshSoon(client);
    vi.advanceTimersByTime(REFRESH_AGAIN_MS);
    expect(invalidate).toHaveBeenCalledTimes(3);
  });

  it("belongs to its own client: closing or cancelling one leaves another's timer alone", () => {
    vi.useFakeTimers();
    const first = fakeClient();
    const second = fakeClient();
    refreshSoon(first.client);
    refreshSoon(second.client);

    setConsoleOpen(first.client, false);
    cancelRefreshSoon(first.client);
    vi.advanceTimersByTime(REFRESH_AGAIN_MS);

    expect(first.invalidate).toHaveBeenCalledTimes(1);
    expect(second.invalidate).toHaveBeenCalledTimes(2);
  });

  it("invalidates the key it is given (the signed-in person's), not another person's", () => {
    vi.useFakeTimers();
    const { invalidate, client } = fakeClient();
    refreshSoon(client, ["wf-console", "sam@example.com"]);
    vi.advanceTimersByTime(REFRESH_AGAIN_MS);
    expect(invalidate).toHaveBeenNthCalledWith(1, { queryKey: ["wf-console", "sam@example.com"] });
    expect(invalidate).toHaveBeenNthCalledWith(2, { queryKey: ["wf-console", "sam@example.com"] });
  });
});

describe("cancelCasePayload", () => {
  it("is built with a fresh dedupe key each call (so the opener must build it once)", () => {
    const a = cancelCasePayload("o1") as { dedupe_key: string };
    const b = cancelCasePayload("o1") as { dedupe_key: string };
    expect(a.dedupe_key).not.toBe(b.dedupe_key);
  });
});

describe("lookupAnswerSample", () => {
  it("builds the system's answer from the lookup's own inputs, so it matches the customer", () => {
    const address = { line1: "1 Main St", city: "Dallas", state: "TX", zip: "75001" };
    expect(lookupAnswerSample({ "Legal name": "Patel Ophthalmology", Address: address })).toEqual({
      legal_name: "Patel Ophthalmology",
      address,
    });
    expect(lookupAnswerSample({ Npi: "1234567893" })).toEqual({ npi: "1234567893" });
  });

  it("gives nothing when the task shows no lookup input", () => {
    expect(lookupAnswerSample({ Customer: "Patel Ophthalmology" })).toBeNull();
  });
});

describe("hinSample", () => {
  it("is made from the customer code, so it matches the customer", () => {
    expect(hinSample("C_MIMS05")).toBe("HINCMIMS05");
    expect(hinSample("")).toBe("");
  });
});
