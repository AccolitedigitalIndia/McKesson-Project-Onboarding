import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { authProvider } from "../auth";
import { TASK_DRAWER, TASKS } from "../content/caseCopy";
import fixture from "../features/case/__tests__/caseDetail.fixture.json";
import { resetReturn } from "../features/queue/returnTo";
import { forgetAccess } from "../lib/access";
import { queryClient } from "../lib/queryClient";
import { routeTree } from "../router";

// Case Details "Tasks" behind the real router: the open and completed tasks the server sends,
// answering a workflow task through its drawer, and completing a later step's task at once.

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;
const posts: { url: string; body: unknown }[] = [];

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const engineTask = {
  id: "c05-S02-6",
  title: "The invitation call failed: retry it, or terminate the case",
  step: "Step 2",
  team: "Onboarding Specialist",
  status: "open",
  answers: [
    { status: "retry", label: "Retry the invitation" },
    { status: "terminate", label: "Terminate the case", requiresNote: true, endsCase: true },
  ],
  canAnswer: true,
};
const ownerTask = {
  id: "c05-S02-9",
  title: "Assign the case to an Onboarding Specialist",
  step: "Step 2",
  team: "Onboarding Team Lead",
  status: "open",
  answers: [],
  canAnswer: false,
};
const tasksBody = {
  role: "onboarding.specialist",
  open: [engineTask, ownerTask],
  completed: [
    {
      id: "c05-t3",
      title: "Request W-9 resubmission",
      origin: "mock",
      team: "Onboarding",
      status: "done",
      outcome: "Complete",
      completedBy: "Sam Specialist",
      completedAt: "2026-12-12T12:00:00Z",
    },
  ],
  assignees: [{ id: "stf-avery", name: "Avery Chen", openCases: 2 }],
};

// What the server answers next; each test may change these.
let postReply: () => Response;
let tasksReply: () => Response;
// What a test changes about the case the server sends.
let caseOverride: Record<string, unknown> = {};

const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
  const url = String(input);
  if (init?.method === "POST") {
    posts.push({ url, body: init.body ? JSON.parse(String(init.body)) : undefined });
    return postReply();
  }
  if (url.startsWith("/api/access"))
    return json({
      status: "granted",
      roles: ["onboarding.specialist"],
      name: "Sam Specialist",
      email: "",
      tenants: [],
      is_super: false,
    });
  if (url.includes("/tasks")) return tasksReply();
  if (url.startsWith("/api/cases/"))
    return json({
      ...fixture.specialist,
      openTasks: 2,
      // The invitation failed: the step 2 task for it is on the Tasks page.
      attention: [
        ...fixture.specialist.attention,
        {
          id: "customer-access",
          kind: "customer_access",
          tone: "red",
          title: "The customer's account could not be created",
          hasTask: true,
        },
      ],
      ...caseOverride,
    });
  if (url.startsWith("/api/notifications")) return json({ items: [], unread: 0 });
  return json({}, 404);
});

beforeEach(() => {
  caseOverride = {};
  posts.length = 0;
  postReply = () => json({ ...engineTask, status: "done", canAnswer: false });
  tasksReply = () => json(tasksBody);
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("scrollTo", vi.fn());
  vi.spyOn(authProvider, "isAuthenticated").mockReturnValue(true);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  queryClient.clear();
  forgetAccess();
  resetReturn();
  fetchMock.mockClear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const settle = async () => {
  for (let i = 0; i < 6; i++) await act(async () => new Promise((r) => setTimeout(r, 0)));
};

async function renderTasks() {
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({
      initialEntries: ["/internal/cases/c05?role=onboarding-specialist&tab=tasks"],
    }),
  });
  await act(async () => {
    root.render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    await router.load();
  });
  await settle();
}

const button = (name: string) =>
  Array.from(document.querySelectorAll("button")).find(
    (b) => b.getAttribute("aria-label") === name || b.textContent?.trim() === name,
  );

/** A button of the open drawer (a row's button can carry the same words). */

describe("Case Details action items", () => {
  it("link what has a task to the Tasks page with Review, and an issue to nothing", async () => {
    const router = createRouter({
      routeTree,
      history: createMemoryHistory({
        initialEntries: ["/internal/cases/c05?role=onboarding-specialist"],
      }),
    });
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
        </QueryClientProvider>,
      );
      await router.load();
    });
    await settle();
    // One Review link: the customer access item's. The open issue has no task to open yet.
    const reviews = Array.from(container.querySelectorAll("a")).filter(
      (a) => a.textContent === "Review",
    );
    expect(reviews).toHaveLength(1);
    const review = reviews[0]!;
    expect(review.getAttribute("aria-label")).toContain("account could not be created");
    expect(review.getAttribute("href")).toContain("tab=tasks");
    await act(async () => review.click());
    await settle();
    expect(container.textContent).toContain(TASKS.openTitle);
  });
});

describe("Case Details next step", () => {
  it("links to the Tasks page when the viewer's next step is a task of theirs", async () => {
    // A case reached through a task (MDM's shell account): nothing else needs the viewer.
    caseOverride = {
      attention: [],
      nextStep: { title: "Respond to a task", hasTask: true },
    };
    const router = createRouter({
      routeTree,
      history: createMemoryHistory({
        initialEntries: ["/internal/cases/c05?role=onboarding-specialist"],
      }),
    });
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
        </QueryClientProvider>,
      );
      await router.load();
    });
    await settle();
    expect(container.textContent).toContain("Respond to a task");
    const reviews = Array.from(container.querySelectorAll("a")).filter(
      (a) => a.textContent === "Review",
    );
    expect(reviews).toHaveLength(1);
    expect(reviews[0]!.getAttribute("href")).toContain("tab=tasks");
  });
});

describe("Case Details tasks", () => {
  it("lists the open and completed tasks, with the open count in the navigation", async () => {
    await renderTasks();
    expect(container.textContent).toContain(TASKS.openTitle);
    expect(container.textContent).toContain(engineTask.title);
    expect(container.textContent).toContain("Step 2 · Onboarding Specialist");
    // A task waits in its team's queue: the engine assigns no one.
    expect(container.textContent).toContain(TASKS.queue("Onboarding Specialist"));
    expect(container.textContent).toContain("Request W-9 resubmission");
    const tasksLink = Array.from(container.querySelectorAll("nav a")).find((a) =>
      a.textContent?.includes("Tasks"),
    );
    expect(tasksLink?.textContent).toContain("2");
  });

  it("answers a workflow task through the drawer, asking for a reason to end the case", async () => {
    await renderTasks();
    await act(async () => button(`${TASKS.answer}: ${engineTask.title}`)!.click());
    const dialog = document.querySelector("dialog[open]")!;
    expect(dialog.textContent).toContain(engineTask.title);

    const terminate = Array.from(dialog.querySelectorAll("label")).find(
      (l) => l.textContent === "Terminate the case",
    )!;
    await act(async () => terminate.click());
    expect(dialog.textContent).toContain(TASK_DRAWER.endsCaseTitle);
    await act(async () => button(TASK_DRAWER.submit)!.click());
    expect(posts).toHaveLength(0);
    expect(dialog.textContent).toContain(TASK_DRAWER.required);

    const retry = Array.from(dialog.querySelectorAll("label")).find(
      (l) => l.textContent === "Retry the invitation",
    )!;
    await act(async () => retry.click());
    await act(async () => button(TASK_DRAWER.submit)!.click());
    await settle();
    expect(posts).toEqual([
      {
        url: "/api/cases/c05/tasks/c05-S02-6/answer?role=onboarding.specialist",
        body: { answer: "retry" },
      },
    ]);
    expect(container.textContent).toContain(TASK_DRAWER.saved.answered(engineTask.title));
  });

  it("keeps the drawer open when the save is refused, with the reason and the reference", async () => {
    postReply = () =>
      json(
        {
          detail: "task_not_open",
          error: { code: "conflict", message: "x", reference: "REF-123" },
        },
        409,
      );
    await renderTasks();
    await act(async () => button(`${TASKS.answer}: ${engineTask.title}`)!.click());
    const dialog = document.querySelector("dialog[open]")!;
    const retry = Array.from(dialog.querySelectorAll("label")).find(
      (l) => l.textContent === "Retry the invitation",
    )!;
    await act(async () => retry.click());
    await act(async () => button(TASK_DRAWER.submit)!.click());
    await settle();
    expect(document.querySelector("dialog[open]")).not.toBeNull();
    expect(dialog.textContent).toContain(TASK_DRAWER.errors.task_not_open);
    expect(dialog.textContent).toContain("REF-123");
    expect(container.textContent).not.toContain(TASK_DRAWER.saved.answered(engineTask.title));
  });

  it("starts each drawer from nothing: the last task's error and choices are gone", async () => {
    postReply = () => json({ detail: "task_not_open" }, 409);
    await renderTasks();
    await act(async () => button(`${TASKS.answer}: ${engineTask.title}`)!.click());
    let dialog = document.querySelector("dialog[open]")!;
    const retry = Array.from(dialog.querySelectorAll("label")).find(
      (l) => l.textContent === "Retry the invitation",
    )!;
    await act(async () => retry.click());
    await act(async () => button(TASK_DRAWER.submit)!.click());
    await settle();
    expect(dialog.textContent).toContain(TASK_DRAWER.errors.task_not_open);
    await act(async () => button(TASK_DRAWER.cancel)!.click());
    await act(async () => button(`${TASKS.answer}: ${engineTask.title}`)!.click());
    dialog = document.querySelector("dialog[open]")!;
    expect(dialog.textContent).toContain(engineTask.title);
    expect(dialog.textContent).not.toContain(TASK_DRAWER.errors.task_not_open);
    expect(dialog.querySelector<HTMLInputElement>("input:checked")).toBeNull();
  });

  it("offers no actions on tasks the viewer may only follow", async () => {
    tasksReply = () =>
      json({
        ...tasksBody,
        readOnly: true,
        open: [{ ...engineTask, canAnswer: false, answers: [] }, ownerTask],
      });
    await renderTasks();
    expect(container.textContent).toContain(engineTask.title);
    expect(button(`${TASKS.answer}: ${engineTask.title}`)).toBeUndefined();
    expect(button(`${TASKS.answer}: ${ownerTask.title}`)).toBeUndefined();
  });

  it.each([403, 404])(
    "takes the tasks down when a refresh answers %i: they are no longer the viewer's to see",
    async (status) => {
      await renderTasks();
      expect(button(`${TASKS.answer}: ${engineTask.title}`)).toBeDefined();
      tasksReply = () => json({ detail: "nope" }, status);
      await act(async () => {
        await queryClient.invalidateQueries({ queryKey: ["staff", "case", "c05"] });
      });
      await settle();
      expect(container.textContent).not.toContain(engineTask.title);
      expect(button(`${TASKS.answer}: ${engineTask.title}`)).toBeUndefined();
    },
  );

  it("says when the tasks could not be loaded, and tries again", async () => {
    tasksReply = () => json({ error: { code: "x", message: "x", reference: "REF-9" } }, 404);
    await renderTasks();
    expect(container.textContent).toContain(TASKS.loadFailed);
    expect(container.textContent).toContain("REF-9");
    tasksReply = () => json(tasksBody);
    await act(async () => button(TASKS.retry)!.click());
    await settle();
    expect(container.textContent).toContain(engineTask.title);
  });
});
