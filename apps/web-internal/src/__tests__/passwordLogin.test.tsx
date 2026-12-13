import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { authProvider } from "../auth";
import { PASSWORD_LOGIN } from "../content/staffCopy";
import { queryClient } from "../lib/queryClient";
import { routeTree } from "../router";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// The dev/QA-only password page (/login/ba): the real route, the real form and the real call, with
// fetch replaced. Nobody is signed in.
let container: HTMLDivElement;
let root: Root;
const assign = vi.fn();
const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(
  async () => new Response("{}", { status: 401 }),
);

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("scrollTo", vi.fn());
  vi.stubGlobal("location", { ...window.location, assign });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  queryClient.clear();
  fetchMock.mockReset();
  fetchMock.mockImplementation(async () => new Response("{}", { status: 401 }));
  assign.mockReset();
  vi.unstubAllGlobals();
});

async function renderAt(path: string) {
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  await act(async () => {
    root.render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    await router.load();
  });
  return router;
}

function type(id: string, value: string) {
  const input = document.getElementById(id) as HTMLInputElement;
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  act(() => {
    setter.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

async function submitForm() {
  await act(async () => {
    document.querySelector("form")!.requestSubmit();
  });
}

// Step 1 (the email) then, once the page has the status, step 2.
async function signIn(email: string, password: string) {
  type("email", email);
  await submitForm();
  if (!document.getElementById("password")) return;
  type("password", password);
  await submitForm();
}

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response> | undefined;
function server(handler: Handler) {
  fetchMock.mockImplementation(
    async (url, init) => handler(url, init) ?? new Response("{}", { status: 401 }),
  );
}
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
const HAS_PASSWORD = { exists: true, password_set: true, questions: null };
const NO_PASSWORD = {
  exists: true,
  password_set: false,
  questions: ["First pet?", "First city?"],
};

const postedTo = (path: string) =>
  fetchMock.mock.calls.filter(([url]) => url === path).map(([, init]) => init);

describe("the dev/QA password page (/login/ba)", () => {
  it("opens for someone who is signed out, without sending them to /login", async () => {
    const router = await renderAt("/login/ba");

    expect(router.state.location.pathname).toBe("/login/ba");
    expect(container.textContent).toContain(PASSWORD_LOGIN.title);
    expect(document.getElementById("password")).toBeNull(); // the email comes first
  });

  it("leaves /login/ba for someone who is already signed in", async () => {
    const signedIn = vi.spyOn(authProvider, "isAuthenticated").mockReturnValue(true);
    try {
      const router = await renderAt("/login/ba");

      expect(router.state.location.pathname).not.toBe("/login/ba");
      expect(container.textContent).not.toContain(PASSWORD_LOGIN.title);
    } finally {
      signedIn.mockRestore();
    }
  });

  it("asks the status for the email, then the password, then loads the app from scratch", async () => {
    server((url) =>
      url === "/auth/password/status"
        ? json(200, HAS_PASSWORD)
        : url === "/auth/password/login"
          ? new Response(null, { status: 204 })
          : undefined,
    );
    await renderAt("/login/ba");

    await signIn(" a@example.com ", "correct horse battery");

    expect(JSON.parse(String(postedTo("/auth/password/status")[0]?.body))).toEqual({
      email: "a@example.com",
    });
    const [init] = postedTo("/auth/password/login");
    expect(init?.credentials).toBe("include");
    expect(JSON.parse(String(init?.body))).toEqual({
      email: "a@example.com",
      password: "correct horse battery",
    });
    expect(assign).toHaveBeenCalledWith("/");
  });

  it("says the email or password is wrong on a 401 and keeps the support reference", async () => {
    server((url) =>
      url === "/auth/password/status"
        ? json(200, HAS_PASSWORD)
        : url === "/auth/password/login"
          ? json(401, { detail: "x", reference: "MCK-AUTH-12345" })
          : undefined,
    );
    await renderAt("/login/ba");

    await signIn("a@example.com", "not the password");

    expect(container.textContent).toContain(PASSWORD_LOGIN.wrong);
    expect(container.textContent).toContain("MCK-AUTH-12345");
    expect(assign).not.toHaveBeenCalled();
    expect((document.getElementById("password") as HTMLInputElement).value).toBe("");
  });

  it("goes to the role-being-set-up page when the server says so (403 role_pending)", async () => {
    server((url) =>
      url === "/auth/password/status"
        ? json(200, HAS_PASSWORD)
        : url === "/auth/password/login"
          ? json(403, { detail: "role_pending" })
          : undefined,
    );
    const router = await renderAt("/login/ba");

    await signIn("a@example.com", "correct horse battery");

    expect(router.state.location.pathname).toBe("/role-pending");
    expect(assign).not.toHaveBeenCalled();
  });

  it("says it is not available where the server has no such route (404)", async () => {
    server(() => new Response("{}", { status: 404 }));
    await renderAt("/login/ba");

    await signIn("a@example.com", "correct horse battery");

    expect(container.textContent).toContain(PASSWORD_LOGIN.unavailable);
    expect(document.getElementById("password")).toBeNull();
  });

  it("shows the generic message when the status call fails (429), not 'not available'", async () => {
    server(() => new Response("{}", { status: 429 }));
    await renderAt("/login/ba");

    type("email", "a@example.com");
    await submitForm();

    expect(container.textContent).toContain(PASSWORD_LOGIN.failed);
    expect(container.textContent).not.toContain(PASSWORD_LOGIN.unavailable);
  });

  it.each([429, 503])(
    "lets the user try again after a %i: Continue runs a fresh lookup and goes on",
    async (failure) => {
      let calls = 0;
      server((url) =>
        url === "/auth/password/status"
          ? ++calls === 1
            ? new Response("{}", { status: failure })
            : json(200, HAS_PASSWORD)
          : undefined,
      );
      await renderAt("/login/ba");
      type("email", "a@example.com");
      await submitForm();
      expect(container.textContent).toContain(PASSWORD_LOGIN.failed);
      expect(container.textContent).toContain(PASSWORD_LOGIN.continue);

      await submitForm();

      expect(postedTo("/auth/password/status")).toHaveLength(2);
      expect(document.getElementById("password")).not.toBeNull();
      expect(container.textContent).not.toContain(PASSWORD_LOGIN.failed);
    },
  );

  it("treats a status answer with a renamed field as a failure, not as 'no password yet'", async () => {
    server((url) =>
      url === "/auth/password/status"
        ? json(200, { exists: true, passwordSet: false, questions: ["a", "b"] })
        : undefined,
    );
    await renderAt("/login/ba");

    type("email", "a@example.com");
    await submitForm();

    expect(container.textContent).toContain(PASSWORD_LOGIN.failed);
    expect(document.getElementById("dob")).toBeNull();
  });

  it("ignores a failure for an address that is no longer the one typed", async () => {
    let answerA: (r: Response) => void = () => {};
    fetchMock.mockImplementation(
      () =>
        new Promise<Response>((resolve) => {
          answerA = resolve;
        }),
    );
    await renderAt("/login/ba");
    type("email", "a@example.com");
    await act(async () => {
      await new Promise((r) => setTimeout(r, 600)); // the lookup for A starts
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    type("email", "b"); // changed while A is in flight
    await act(async () => {
      answerA(new Response("{}", { status: 500 }));
      await new Promise((r) => setTimeout(r, 50));
    });

    expect(container.textContent).not.toContain(PASSWORD_LOGIN.failed);
  });

  it("keeps the email in a hidden field on the password step for password managers", async () => {
    server((url) => (url === "/auth/password/status" ? json(200, HAS_PASSWORD) : undefined));
    await renderAt("/login/ba");
    type("email", "a@example.com");
    await submitForm();

    const hidden = document.querySelector(
      'form input[type="email"][autocomplete="username"]',
    ) as HTMLInputElement;
    expect(hidden.value).toBe("a@example.com");
    expect(hidden.readOnly).toBe(true);
    expect(hidden.className).toContain("sr-only");
    expect(hidden.hasAttribute("aria-hidden")).toBe(false);
    expect(hidden.tabIndex).toBe(-1);
  });

  it("shows a message and no way on for an address that is not a user", async () => {
    server((url) =>
      url === "/auth/password/status"
        ? json(200, { exists: false, password_set: false, questions: null })
        : undefined,
    );
    await renderAt("/login/ba");

    type("email", "nobody@example.com");
    await submitForm();

    expect(container.textContent).toContain(PASSWORD_LOGIN.noAccount);
    expect(document.getElementById("password")).toBeNull();
    expect(document.getElementById("dob")).toBeNull();
  });

  it("shows the button for a well-formed address and looks it up once the typing stops", async () => {
    server((url) => (url === "/auth/password/status" ? json(200, HAS_PASSWORD) : undefined));
    await renderAt("/login/ba");
    expect(container.textContent).not.toContain(PASSWORD_LOGIN.continue);

    type("email", "a@example");
    expect(container.textContent).not.toContain(PASSWORD_LOGIN.continue);
    type("email", "a@example.com");
    expect(container.textContent).toContain(PASSWORD_LOGIN.continue);
    expect(fetchMock).not.toHaveBeenCalled();
    await act(async () => {
      await new Promise((r) => setTimeout(r, 700));
    });

    expect(container.textContent).toContain(PASSWORD_LOGIN.continue);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("sends nothing when the email is empty", async () => {
    await renderAt("/login/ba");

    await signIn("", "");

    expect(fetchMock).not.toHaveBeenCalled();
  });

  describe("a staff member who has not chosen a password yet", () => {
    async function toSetup() {
      await renderAt("/login/ba");
      type("email", "a@example.com");
      await submitForm();
      expect(document.getElementById("dob")).not.toBeNull();
    }
    function fillSetup(password = "a brand new password", repeat = password) {
      type("dob", "1990-04-02");
      type("answer1", "Rex");
      type("answer2", "Lisbon");
      type("new-password", password);
      type("repeat-password", repeat);
    }

    it("asks for the date of birth, the two questions and the new password twice", async () => {
      server((url) => (url === "/auth/password/status" ? json(200, NO_PASSWORD) : undefined));
      await toSetup();

      expect(container.textContent).toContain(PASSWORD_LOGIN.setupTitle);
      expect(container.textContent).toContain("First pet?");
      expect(container.textContent).toContain("First city?");
      expect(document.getElementById("repeat-password")).not.toBeNull();
    });

    it("drops the date and the answers as soon as the password is set, before the sign-in ends", async () => {
      server((url) =>
        url === "/auth/password/status"
          ? json(200, NO_PASSWORD)
          : url === "/auth/password/set-password"
            ? new Response(null, { status: 204 })
            : url === "/auth/password/login"
              ? new Promise<Response>(() => {}) // the sign-in never ends
              : undefined,
      );
      await toSetup();
      fillSetup();
      await act(async () => {
        document.querySelector("form")!.requestSubmit();
        await new Promise((r) => setTimeout(r, 20));
      });

      expect(postedTo("/auth/password/login")).toHaveLength(1);
      for (const id of ["dob", "answer1", "answer2", "new-password", "repeat-password"]) {
        expect((document.getElementById(id) as HTMLInputElement).value).toBe("");
      }
    });

    it("sets the password, then signs in with it", async () => {
      server((url) =>
        url === "/auth/password/status"
          ? json(200, NO_PASSWORD)
          : url === "/auth/password/set-password" || url === "/auth/password/login"
            ? new Response(null, { status: 204 })
            : undefined,
      );
      await toSetup();
      fillSetup();
      await submitForm();

      expect(JSON.parse(String(postedTo("/auth/password/set-password")[0]?.body))).toEqual({
        email: "a@example.com",
        dob: "1990-04-02",
        answer_1: "Rex",
        answer_2: "Lisbon",
        password: "a brand new password",
      });
      expect(postedTo("/auth/password/login")).toHaveLength(1);
      expect(assign).toHaveBeenCalledWith("/");
    });

    it("goes to the password step, with a message, when the sign-in call fails after the password was set", async () => {
      server((url) =>
        url === "/auth/password/status"
          ? json(200, NO_PASSWORD)
          : url === "/auth/password/set-password"
            ? new Response(null, { status: 204 })
            : url === "/auth/password/login"
              ? Promise.reject(new Error("network"))
              : undefined,
      );
      await toSetup();
      fillSetup();
      await submitForm();

      expect(document.getElementById("password")).not.toBeNull();
      expect(container.textContent).toContain(PASSWORD_LOGIN.passwordSetSignIn);
      expect(container.textContent).toContain("a@example.com");
      expect(postedTo("/auth/password/set-password")).toHaveLength(1);
    });

    it("says what is missing, without calling the server, when the date or an answer is empty", async () => {
      server((url) => (url === "/auth/password/status" ? json(200, NO_PASSWORD) : undefined));
      await toSetup();
      type("answer1", "Rex");
      type("answer2", "Lisbon");
      type("new-password", "a brand new password");
      type("repeat-password", "a brand new password");
      await submitForm(); // no date: a half-typed date box gives an empty value
      expect(container.textContent).toContain(PASSWORD_LOGIN.dobMissing);

      type("dob", "1990-04-02");
      type("answer2", "  ");
      await submitForm();
      expect(container.textContent).toContain(PASSWORD_LOGIN.answersMissing);
      expect(postedTo("/auth/password/set-password")).toHaveLength(0);
    });

    it("does not call the server when the two passwords differ", async () => {
      server((url) => (url === "/auth/password/status" ? json(200, NO_PASSWORD) : undefined));
      await toSetup();
      fillSetup("a brand new password", "a different password");
      await submitForm();

      expect(container.textContent).toContain(PASSWORD_LOGIN.passwordsDiffer);
      expect(postedTo("/auth/password/set-password")).toHaveLength(0);
    });

    it("says the details do not match on a 401, keeps the answers and drops the passwords", async () => {
      server((url) =>
        url === "/auth/password/status"
          ? json(200, NO_PASSWORD)
          : url === "/auth/password/set-password"
            ? json(401, { detail: "x", reference: "MCK-AUTH-54321" })
            : undefined,
      );
      await toSetup();
      fillSetup();
      await submitForm();

      expect(container.textContent).toContain(PASSWORD_LOGIN.setupWrong);
      expect(container.textContent).toContain("MCK-AUTH-54321");
      expect(postedTo("/auth/password/login")).toHaveLength(0);
      expect((document.getElementById("answer1") as HTMLInputElement).value).toBe("Rex");
      expect((document.getElementById("new-password") as HTMLInputElement).value).toBe("");
    });

    it.each([422, 429, 500])(
      "says something went wrong, not 'answer both questions', on a %i that is not a password rule",
      async (status) => {
        server((url) =>
          url === "/auth/password/status"
            ? json(200, NO_PASSWORD)
            : url === "/auth/password/set-password"
              ? json(status, { detail: "other" })
              : undefined,
        );
        await toSetup();
        fillSetup();
        await submitForm();

        expect(container.textContent).toContain(PASSWORD_LOGIN.failed);
        expect(container.textContent).not.toContain(PASSWORD_LOGIN.answersMissing);
      },
    );

    it("shows the reference of the standard error envelope on a server error", async () => {
      server((url) =>
        url === "/auth/password/status"
          ? json(200, NO_PASSWORD)
          : url === "/auth/password/set-password"
            ? json(500, { error: { code: "internal_error", message: "m", reference: "ab12-cd34" } })
            : undefined,
      );
      await toSetup();
      fillSetup();
      await submitForm();

      expect(container.textContent).toContain("ab12-cd34");
    });

    it("marks the field the message is about and focuses it after a failed submit", async () => {
      server((url) => (url === "/auth/password/status" ? json(200, NO_PASSWORD) : undefined));
      await toSetup();
      fillSetup("short", "short");
      await submitForm();
      const password = document.getElementById("new-password")!;
      expect(password.getAttribute("aria-invalid")).toBe("true");
      expect(password.getAttribute("aria-describedby")).toContain("ba-error");
      expect(document.activeElement).toBe(password);

      type("new-password", "a brand new password");
      type("repeat-password", "a different password");
      await submitForm();
      const repeat = document.getElementById("repeat-password")!;
      expect(repeat.getAttribute("aria-invalid")).toBe("true");
      expect(repeat.getAttribute("aria-describedby")).toContain("ba-error");
      expect(password.getAttribute("aria-invalid")).toBeNull();
      expect(document.activeElement).toBe(repeat);
    });

    it("focuses the message when no field is to blame (401)", async () => {
      server((url) =>
        url === "/auth/password/status"
          ? json(200, NO_PASSWORD)
          : url === "/auth/password/set-password"
            ? json(401, { detail: "x" })
            : undefined,
      );
      await toSetup();
      fillSetup();
      await submitForm();

      expect(document.activeElement).toBe(document.getElementById("ba-error")?.parentElement);
    });

    it("tells the user the password rule on a 422", async () => {
      server((url) =>
        url === "/auth/password/status"
          ? json(200, NO_PASSWORD)
          : url === "/auth/password/set-password"
            ? json(422, { detail: "password_rules", message: "never shown" })
            : undefined,
      );
      await toSetup();
      fillSetup("short", "short");
      await submitForm();

      expect(container.textContent).toContain(PASSWORD_LOGIN.passwordRules);
      expect(container.textContent).not.toContain("never shown");
    });
  });
});
