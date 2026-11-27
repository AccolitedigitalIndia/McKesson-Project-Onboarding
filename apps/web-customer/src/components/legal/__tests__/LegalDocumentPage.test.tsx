// Author: Mehzabeen Malik

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { authProvider } from "../../../lib/auth";
import { legalDocumentQueryKey } from "../../../hooks/legal/useLegalDocument";
import { LegalDocumentPage } from "../LegalDocumentPage";

beforeAll(() => {
  window.scrollTo = () => {};
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const TERMS = {
  slug: "terms-of-use",
  title: "McKesson Website Terms of Use",
  lastUpdated: "May 12, 2023",
  sections: [
    {
      heading: "1. Introduction and Acceptance",
      html:
        '<p>Read the <a href="/legal/privacy-notice" rel="noopener noreferrer">PRIVACY NOTICE</a>' +
        ' and <a href="https://www.mckesson.com/" target="_blank" rel="noopener noreferrer">mckesson.com</a>.</p>',
    },
    { heading: "2. Age Restriction", html: "<p>Adults only.</p>" },
  ],
};

function stubFetch(response: Response) {
  const fetchMock = vi.fn(async (_input: RequestInfo | URL) => response);
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderPage(
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
) {
  const rootRoute = createRootRoute({ component: () => <Outlet /> });
  const routes = [
    createRoute({
      getParentRoute: () => rootRoute,
      path: "/legal/terms-of-use",
      component: () => <LegalDocumentPage slug="terms-of-use" />,
    }),
    createRoute({
      getParentRoute: () => rootRoute,
      path: "/legal/privacy-notice",
      component: () => <h1>Privacy page</h1>,
    }),
    createRoute({ getParentRoute: () => rootRoute, path: "/login", component: () => null }),
    createRoute({ getParentRoute: () => rootRoute, path: "/", component: () => null }),
  ];
  const router = createRouter({
    routeTree: rootRoute.addChildren(routes),
    history: createMemoryHistory({ initialEntries: ["/legal/terms-of-use"] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

describe("LegalDocumentPage", () => {
  it("shows the document from the BFF on the legal page template", async () => {
    const fetchMock = stubFetch(Response.json(TERMS));
    renderPage();
    expect(
      await screen.findByRole("heading", { level: 1, name: "McKesson Website Terms of Use" }),
    ).toBeTruthy();
    expect(String(fetchMock.mock.calls[0]?.[0])).toMatch(/\/legal\/terms-of-use$/);
    expect(screen.getByText("May 12, 2023", { exact: false })).toBeTruthy();
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "1. Introduction and Acceptance",
      "2. Age Restriction",
    ]);
    expect(screen.getByRole("link", { name: "Back to sign in" }).getAttribute("href")).toBe(
      "/login",
    );
  });

  it("tells screen readers which links open a new tab", async () => {
    stubFetch(Response.json(TERMS));
    renderPage();
    const external = await screen.findByRole("link", { name: /mckesson\.com/ });
    expect(external.textContent).toBe("mckesson.com (opens in a new tab)");
    expect(screen.getByRole("link", { name: "PRIVACY NOTICE" }).textContent).toBe("PRIVACY NOTICE");
  });

  it("opens links to other portal pages inside the app", async () => {
    stubFetch(Response.json(TERMS));
    const router = renderPage();
    const link = await screen.findByRole("link", { name: "PRIVACY NOTICE" });
    await act(async () => {
      fireEvent.click(link);
    });
    expect(router.state.location.pathname).toBe("/legal/privacy-notice");
    expect(await screen.findByRole("heading", { name: "Privacy page" })).toBeTruthy();
  });

  it("keeps the title and gives the reference when the text can't be loaded", async () => {
    stubFetch(
      Response.json(
        { error: { code: "content_unavailable", message: "x", reference: "ref-123" } },
        { status: 503 },
      ),
    );
    renderPage();
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Terms of Use");
    expect(screen.getByRole("alert").textContent).toContain("Reference: ref-123");
    expect(screen.getByRole("button", { name: /Try again/ })).toBeTruthy();
  });

  it("leads someone signed in back to the portal instead of sign-in", async () => {
    vi.spyOn(authProvider, "isAuthenticated").mockReturnValue(true);
    stubFetch(Response.json(TERMS));
    renderPage();
    const back = await screen.findByRole("link", { name: "Back to OnBoard" });
    expect(back.getAttribute("href")).toBe("/");
    expect(screen.queryByRole("link", { name: "Back to sign in" })).toBeNull();
  });

  it("shows a form document (Do Not Sell) in a frame on the template", async () => {
    stubFetch(
      Response.json({
        slug: "terms-of-use",
        title: "Do Not Sell My Information",
        lastUpdated: null,
        sections: [],
        embedUrl: "https://privacyportal.onetrust.com/webform/a/b",
      }),
    );
    renderPage();
    const frame = await screen.findByTitle("Do Not Sell My Information");
    expect(frame.getAttribute("src")).toBe("https://privacyportal.onetrust.com/webform/a/b");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
      "Do Not Sell My Information",
    );
  });

  it("keeps the document it already has when a background refresh fails", async () => {
    const fetchMock = stubFetch(
      Response.json(
        { error: { code: "content_unavailable", message: "x", reference: "ref-9" } },
        { status: 503 },
      ),
    );
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    // A stale copy is cached, so opening the page refetches it, and that fails.
    queryClient.setQueryData(legalDocumentQueryKey("terms-of-use"), TERMS, { updatedAt: 0 });
    renderPage(queryClient);
    await waitFor(() =>
      expect(queryClient.getQueryState(legalDocumentQueryKey("terms-of-use"))?.status).toBe(
        "error",
      ),
    );
    expect(fetchMock).toHaveBeenCalled();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
      "McKesson Website Terms of Use",
    );
    expect(screen.getAllByRole("heading", { level: 2 })).toHaveLength(2);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
