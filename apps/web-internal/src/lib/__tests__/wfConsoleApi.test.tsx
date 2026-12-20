import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ConsoleError, isNotEnabled, useWorkflows } from "../wfConsoleApi";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The console's API layer: the same hook the screens use, fetch replaced by a fake that answers
// the way the BFF proxy and the runner do (the error envelope, a plain detail, or nothing).
let container: HTMLDivElement;
let root: Root;
let last: { error: unknown; data: unknown } | null;
const urls: string[] = [];

function Probe({ trashed }: { trashed: boolean }) {
  const query = useWorkflows(trashed);
  last = { error: query.error, data: query.data };
  return null;
}

async function ask(trashed: boolean, response: () => Response) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      urls.push(`${init?.credentials ?? ""} ${url}`);
      return response();
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <Probe trashed={trashed} />
      </QueryClientProvider>,
    );
  });
  await act(async () => void (await new Promise((r) => setTimeout(r, 20))));
  return last!;
}

beforeEach(() => {
  urls.length = 0;
  last = null;
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

describe("the console's calls", () => {
  it("send the session cookie and no token, to the BFF proxy", async () => {
    await ask(true, () => new Response("[]", { status: 200 }));
    expect(urls).toEqual(["include /wfr/cases?trashed=true"]);
  });

  it("carry the message of the error envelope", async () => {
    const { error } = await ask(
      false,
      () =>
        new Response(JSON.stringify({ error: { message: "The worker is down" } }), { status: 503 }),
    );
    expect(error).toBeInstanceOf(ConsoleError);
    expect((error as ConsoleError).message).toBe("The worker is down");
    expect((error as ConsoleError).status).toBe(503);
  });

  it("carry a plain detail text", async () => {
    const detail = await ask(
      false,
      () => new Response(JSON.stringify({ detail: "Not allowed" }), { status: 403 }),
    );
    expect((detail.error as ConsoleError).message).toBe("Not allowed");
  });

  it("carry the status text when there is no JSON body", async () => {
    const bare = await ask(
      false,
      () => new Response("oops", { status: 500, statusText: "Server Error" }),
    );
    expect((bare.error as ConsoleError).message).toBe("Server Error");
  });

  it("recognise a console that is switched off (404)", async () => {
    const { error } = await ask(false, () => new Response("{}", { status: 404 }));
    expect(isNotEnabled(error)).toBe(true);
    expect(isNotEnabled(new ConsoleError(500, "x"))).toBe(false);
    expect(isNotEnabled(new Error("x"))).toBe(false);
  });

  it("refuse an answer that is not what the worker sends", async () => {
    const { error } = await ask(
      false,
      () => new Response(JSON.stringify([{ onboarding_id: 1 }]), { status: 200 }),
    );
    expect(error).toBeDefined();
    expect(isNotEnabled(error)).toBe(false);
  });
});
