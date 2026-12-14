import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { USER_IMPORT } from "../content/staffCopy";
import { UserImport, TEMPLATE_URL } from "../components/app/UserImport";
import { postUserImport } from "../lib/passwordUsersApi";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The admin's CSV import section: the real component and the real call, with fetch replaced.
let container: HTMLDivElement;
let root: Root;
const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root.render(
      <QueryClientProvider client={new QueryClient()}>
        <UserImport />
      </QueryClientProvider>,
    );
  });
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

function choose(content: string, name = "people.csv") {
  const input = document.getElementById("user-import-file") as HTMLInputElement;
  const file = new File([content], name, { type: "text/csv" });
  Object.defineProperty(input, "files", { value: [file], configurable: true });
  act(() => {
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

async function submit() {
  await act(async () => {
    container.querySelector("form")!.requestSubmit();
    await new Promise((r) => setTimeout(r, 20));
  });
}

describe("the user import section", () => {
  it("links the template that is kept in the code base", () => {
    const link = container.querySelector("a[download]") as HTMLAnchorElement;
    expect(link.getAttribute("href")).toBe(TEMPLATE_URL);
    expect(TEMPLATE_URL).toBe("/templates/user-import-template.csv");
  });

  it("asks for a file first and sends nothing without one", async () => {
    await submit();

    expect(container.textContent).toContain(USER_IMPORT.chooseFile);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("posts the file as text/csv and reports what was created", async () => {
    fetchMock.mockResolvedValue(
      json(200, {
        created: 2,
        exists: 1,
        rows: [
          { line: 2, status: "created" },
          { line: 3, status: "exists" },
          { line: 4, status: "created" },
        ],
      }),
    );
    choose("email,display_name\na@example.com,A\n");
    await submit();

    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("/api/admin/password-users/import");
    expect(init?.method).toBe("POST");
    expect(init?.credentials).toBe("include");
    expect((init?.headers as Record<string, string>)["Content-Type"]).toBe("text/csv");
    expect(init?.body).toBe("email,display_name\na@example.com,A\n");
    expect(container.textContent).toContain(USER_IMPORT.done(2, 1));
    expect((document.getElementById("user-import-file") as HTMLInputElement).value).toBe("");
  });

  it("lists every problem with its line and column when the file is refused (422)", async () => {
    fetchMock.mockResolvedValue(
      json(422, {
        errors: [
          { line: 2, column: "role", message: "No such staff role." },
          { line: 0, column: "", message: "The file is empty." },
        ],
      }),
    );
    choose("x");
    await submit();

    expect(container.textContent).toContain(USER_IMPORT.rejectedTitle);
    expect(container.textContent).toContain("Line 2, role: No such staff role.");
    expect(container.textContent).toContain("File: The file is empty.");
    expect(container.textContent).not.toContain("already existed");
  });

  it.each([
    [404, USER_IMPORT.unavailable],
    [403, USER_IMPORT.forbidden],
    [401, USER_IMPORT.forbidden],
    [415, USER_IMPORT.notCsv],
    [413, USER_IMPORT.tooLarge],
    [500, USER_IMPORT.failed],
  ])("shows a plain message for a %i answer", async (status, text) => {
    fetchMock.mockResolvedValue(json(status, {}));
    choose("x");
    await submit();

    expect(container.textContent).toContain(text);
  });

  it("sends a file once when submitted twice while it is being read", async () => {
    fetchMock.mockResolvedValue(json(200, { created: 1, exists: 0, rows: [] }));
    choose("x");
    await act(async () => {
      const form = container.querySelector("form")!;
      form.requestSubmit();
      form.requestSubmit();
      await new Promise((r) => setTimeout(r, 30));
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("refuses a file that is too large without sending it", async () => {
    choose("x".repeat(257 * 1024));
    await submit();

    expect(container.textContent).toContain(USER_IMPORT.tooLarge);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("never shows server text that is not a problem sentence in the expected shape", async () => {
    fetchMock.mockResolvedValue(json(422, { errors: ["<img src=x>", { line: "2", message: 5 }] }));
    choose("x");
    await submit();

    expect(container.textContent).toContain(USER_IMPORT.failed); // nothing usable: generic message
    expect(container.innerHTML).not.toContain("<img");
  });
});

describe("the user import section, when the success answer has an unexpected shape", () => {
  it("says it failed instead of reporting an import of nothing", async () => {
    fetchMock.mockResolvedValue(json(200, { created: "1" }));
    choose("x");
    await submit();

    expect(container.textContent).toContain(USER_IMPORT.failed);
    expect(container.textContent).not.toContain(USER_IMPORT.rejectedTitle);
  });
});

describe("postUserImport", () => {
  it("returns a well-formed success answer", async () => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockResolvedValue(
      json(200, { created: 1, exists: 0, rows: [{ line: 2, status: "created" }] }),
    );

    expect(await postUserImport("x")).toEqual({
      ok: true,
      created: 1,
      exists: 0,
      rows: [{ line: 2, status: "created" }],
    });
  });

  it("refuses a success answer in another shape (a renamed field, an unknown row status)", async () => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockResolvedValue(json(200, { created: 1, existing: 0, rows: [] }));
    await expect(postUserImport("x")).rejects.toThrow();

    fetchMock.mockResolvedValue(
      json(200, { created: 1, exists: 0, rows: [{ line: 3, status: "weird" }] }),
    );
    await expect(postUserImport("x")).rejects.toThrow();
  });

  it("keeps no problems from a 422 in another shape", async () => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockResolvedValue(json(422, { errors: [{ line: 2, msg: "renamed" }] }));

    expect(await postUserImport("x")).toEqual({ ok: false, status: 422, problems: [] });
  });
});
