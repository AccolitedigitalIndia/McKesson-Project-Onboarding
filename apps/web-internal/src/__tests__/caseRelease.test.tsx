import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { authProvider } from "../auth";
import { OVERVIEW, RELEASE } from "../content/caseCopy";
import fixture from "../features/case/__tests__/caseDetail.fixture.json";
import { resetReturn } from "../features/queue/returnTo";
import { forgetAccess } from "../lib/access";
import { queryClient } from "../lib/queryClient";
import { routeTree } from "../router";

// Sales on a case that waits for its release: Review & release on the Overview, and Start
// Onboarding from the case page (the same release as the dashboard's).

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;
const posts: { url: string; body: unknown }[] = [];

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const review = {
  fields: [
    {
      label: "Number of locations",
      opportunity: "1",
      external: "2",
      source: "LexisNexis",
      check: "differs",
    },
    {
      label: "NPI",
      opportunity: "1093847562",
      external: "1093847562",
      source: "NPI registry",
      check: "match",
    },
  ],
  issues: [
    {
      id: "r1",
      field: "Number of locations",
      text: "Opportunity says 1 location; LexisNexis lists 2.",
      opportunity: "1",
      external: "2",
      source: "LexisNexis",
    },
  ],
  config: [
    {
      key: "gpo",
      label: "GPO enrollment",
      value: "Required",
      options: ["Required", "Not required"],
    },
  ],
  openIssues: 1,
  canEdit: true,
  contact: "Dr. Mei Chen",
};
const waiting = {
  ...fixture.specialist,
  role: "bd.sales_ae",
  readOnly: false,
  notices: [],
  nextStep: { title: "Review & release", text: null },
  case: { ...fixture.specialist.case, status: "ready_for_review", actions: ["release"] },
  releaseReview: review,
};
const released = {
  ...waiting,
  nextStep: null,
  case: { ...waiting.case, status: "in_progress", actions: [] },
  releaseReview: null,
};

let caseReply: () => Response;
let postReply: () => Response;

const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
  const url = String(input);
  if (init?.method === "POST") {
    posts.push({ url, body: init.body ? JSON.parse(String(init.body)) : undefined });
    return postReply();
  }
  if (url.startsWith("/api/access"))
    return json({
      status: "granted",
      roles: ["bd.sales_ae"],
      name: "Max Manager",
      email: "",
      tenants: [],
      is_super: false,
    });
  if (url.startsWith("/api/cases/")) return caseReply();
  if (url.startsWith("/api/notifications")) return json({ items: [], unread: 0 });
  return json({}, 404);
});

beforeEach(() => {
  posts.length = 0;
  caseReply = () => json(waiting);
  postReply = () => json(review);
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

async function renderCase() {
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: ["/internal/cases/c05?role=bd-sales-ae"] }),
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

const buttons = (name: string) =>
  Array.from(document.querySelectorAll("button")).filter(
    (b) => b.getAttribute("aria-label") === name || b.textContent?.trim() === name,
  );
const dialog = () => document.querySelector("dialog[open]")!;
const inDialog = (name: string) =>
  Array.from(dialog().querySelectorAll("button")).find(
    (b) => b.textContent?.trim() === name,
  ) as HTMLButtonElement;
const label = (text: string) =>
  Array.from(dialog().querySelectorAll("label")).find((l) => l.textContent === text)!;
const type = async (id: string, value: string) => {
  const field = document.getElementById(id) as HTMLTextAreaElement;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(
      field,
      value,
    );
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
};

describe("Case Details Review & release", () => {
  it("shows Sales the comparison, the issues and the configuration, with Start Onboarding", async () => {
    await renderCase();
    expect(container.textContent).toContain(RELEASE.title);
    expect(container.textContent).toContain("Number of locations");
    expect(container.textContent).toContain("Differs");
    expect(container.textContent).toContain("Match");
    // Each difference is an action item with its own buttons, not a list inside the review.
    const item = Array.from(container.querySelectorAll('[data-type="warning"]')).find((a) =>
      a.textContent?.includes("Opportunity says 1 location; LexisNexis lists 2."),
    )!;
    expect(item.textContent).toContain("Number of locations");
    expect(item.querySelectorAll("button")).toHaveLength(2);
    expect(item.closest("section")?.querySelector("h2")?.textContent).toBe(OVERVIEW.actionsTitle);
    expect(container.textContent).toContain("GPO enrollment");
    expect(container.textContent).toContain(RELEASE.footOpen(1));
    // On the next step and under the review.
    expect(buttons(RELEASE.start)).toHaveLength(2);
  });

  it("starts onboarding after a confirmation, with an issue still open", async () => {
    postReply = () => json({ caseId: "c05" });
    await renderCase();
    await act(async () => buttons(RELEASE.start)[0]!.click());
    expect(posts).toHaveLength(0);
    expect(dialog().textContent).toContain("Dr. Mei Chen");
    expect(dialog().textContent).toContain(RELEASE.startOpen(1));

    caseReply = () => json(released);
    await act(async () => inDialog(RELEASE.start).click());
    await settle();
    expect(posts).toEqual([{ url: "/api/cases/c05/release", body: undefined }]);
    expect(container.textContent).toContain(RELEASE.started);
    expect(container.textContent).not.toContain(RELEASE.title);
    expect(buttons(RELEASE.start)).toHaveLength(0);
  });

  it("resolves an issue with the value to use", async () => {
    await renderCase();
    await act(async () => buttons(RELEASE.resolveOf("Number of locations"))[0]!.click());
    await act(async () => inDialog(RELEASE.resolve).click());
    expect(posts).toHaveLength(0);
    expect(dialog().textContent).toContain(RELEASE.chooseValue);

    await act(async () => label(RELEASE.externalValue("LexisNexis", "2")).click());
    await act(async () => inDialog(RELEASE.resolve).click());
    await settle();
    expect(posts).toEqual([
      {
        url: "/api/cases/c05/release-review/issues/r1",
        body: { action: "resolve", use: "external" },
      },
    ]);
    expect(container.textContent).toContain(RELEASE.saved.resolved);
  });

  it("overrides an issue only with a reason", async () => {
    await renderCase();
    await act(async () => buttons(RELEASE.overrideOf("Number of locations"))[0]!.click());
    await act(async () => inDialog(RELEASE.override).click());
    expect(posts).toHaveLength(0);
    await type("release-note", " One site is closing. ");
    await act(async () => inDialog(RELEASE.override).click());
    await settle();
    expect(posts[0]).toEqual({
      url: "/api/cases/c05/release-review/issues/r1",
      body: { action: "override", note: "One site is closing." },
    });
  });

  it("changes a preset setting with a reason, and shows a refusal in the drawer", async () => {
    postReply = () =>
      json(
        { detail: "not_ready_for_review", error: { code: "c", message: "x", reference: "REF-7" } },
        409,
      );
    await renderCase();
    await act(async () => buttons(RELEASE.changeOf("GPO enrollment"))[0]!.click());
    await act(async () => label("Not required").click());
    await type("release-note", "Not a GPO member.");
    await act(async () => inDialog(RELEASE.save).click());
    await settle();
    expect(posts[0]).toEqual({
      url: "/api/cases/c05/release-review/config/gpo",
      body: { value: "Not required", reason: "Not a GPO member." },
    });
    expect(dialog().textContent).toContain(RELEASE.errors.not_ready_for_review);
    expect(dialog().textContent).toContain("REF-7");
  });
});
