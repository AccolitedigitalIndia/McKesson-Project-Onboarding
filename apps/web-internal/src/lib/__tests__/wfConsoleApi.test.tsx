import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  ConsoleError,
  ConsoleSubjectContext,
  isNotEnabled,
  useConsoleKey,
  useWorkflows,
} from "../wfConsoleApi";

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

  it("carry the reference of the error envelope", async () => {
    const { error } = await ask(
      false,
      () =>
        new Response(
          JSON.stringify({ error: { code: "access_denied", message: "No", reference: "REF-1" } }),
          { status: 403 },
        ),
    );
    expect((error as ConsoleError).reference).toBe("REF-1");
    expect((error as ConsoleError).code).toBe("access_denied");
  });

  it("carry a plain detail text", async () => {
    const detail = await ask(
      false,
      () => new Response(JSON.stringify({ detail: "Not allowed" }), { status: 403 }),
    );
    expect((detail.error as ConsoleError).message).toBe("Not allowed");
  });

  it("join the messages of a validation error (a FastAPI 422), with the field names", async () => {
    const { error } = await ask(
      false,
      () =>
        new Response(
          JSON.stringify({
            detail: [
              {
                loc: ["body", "days"],
                msg: "Input should be a valid integer",
                type: "int_parsing",
              },
              { loc: ["query", "onboarding_id"], msg: "Field required", type: "missing" },
              { loc: [], msg: "Value error" },
            ],
          }),
          { status: 422, statusText: "Unprocessable Entity" },
        ),
    );
    expect((error as ConsoleError).message).toBe(
      "days: Input should be a valid integer; onboarding_id: Field required; Value error",
    );
  });

  it("fall back to the status text for a detail list with no message in it", async () => {
    const { error } = await ask(
      false,
      () =>
        new Response(JSON.stringify({ detail: [{ loc: ["body"] }, 7] }), {
          status: 422,
          statusText: "Unprocessable Entity",
        }),
    );
    expect((error as ConsoleError).message).toBe("Unprocessable Entity");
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

describe("the console's query keys", () => {
  let key: readonly unknown[] = [];
  function KeyProbe() {
    key = useConsoleKey();
    return null;
  }
  const render = async (subject: string | null) => {
    await act(async () => {
      root.render(
        subject === null ? (
          <KeyProbe />
        ) : (
          <ConsoleSubjectContext.Provider value={subject}>
            <KeyProbe />
          </ConsoleSubjectContext.Provider>
        ),
      );
    });
    return key;
  };

  it("start with the signed-in person, so another person's rows cannot be reached", async () => {
    expect(await render("sam@example.com")).toEqual(["wf-console", "sam@example.com"]);
    expect(await render("ana@example.com")).toEqual(["wf-console", "ana@example.com"]);
    expect(await render(null)).toEqual(["wf-console", ""]);
  });

  it("keep one person's cached list away from another's", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const seen: unknown[] = [];
    function List() {
      const query = useWorkflows(false);
      seen.push(query.data);
      return null;
    }
    const mount = async (subject: string) => {
      await act(async () => {
        root.render(
          <QueryClientProvider client={client}>
            <ConsoleSubjectContext.Provider value={subject}>
              <List />
            </ConsoleSubjectContext.Provider>
          </QueryClientProvider>,
        );
      });
      await act(async () => void (await new Promise((r) => setTimeout(r, 20))));
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("[]", { status: 200 })),
    );

    await mount("sam@example.com");
    expect(client.getQueryData(["wf-console", "sam@example.com", "workflows", false])).toEqual([]);
    seen.length = 0;

    // Another person on the same client: the first render must not show Sam's rows.
    await mount("ana@example.com");
    expect(seen[0]).toBeUndefined();
    expect(client.getQueryData(["wf-console", "ana@example.com", "workflows", false])).toEqual([]);
  });
});
