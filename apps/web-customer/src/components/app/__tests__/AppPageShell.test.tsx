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
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AppPageShell } from "../AppPageShell";

function renderShell() {
  const rootRoute = createRootRoute({ component: () => <Outlet /> });
  const routes = [
    createRoute({
      getParentRoute: () => rootRoute,
      path: "/",
      component: () => <AppPageShell>Home</AppPageShell>,
    }),
    createRoute({ getParentRoute: () => rootRoute, path: "/legal/$slug", component: () => null }),
  ];
  const router = createRouter({
    routeTree: rootRoute.addChildren(routes),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

describe("AppPageShell footer", () => {
  it("links the legal documents to the portal's own pages, in the same tab", async () => {
    renderShell();
    const nav = await screen.findByRole("navigation", { name: "Legal" });
    for (const [name, href] of [
      ["Terms of Use", "/legal/terms-of-use"],
      ["Do Not Sell My Information", "/legal/do-not-sell"],
    ]) {
      const link = within(nav).getByRole("link", { name });
      expect(link.getAttribute("href")).toBe(href);
      expect(link.hasAttribute("target")).toBe(false);
    }
    // Until McKesson approves bringing it in, the Privacy Notice is McKesson's page, in a new tab.
    const privacy = within(nav).getByRole("link", { name: /Privacy Notice/ });
    expect(privacy.getAttribute("href")).toBe("https://www.mckesson.com/utility/privacy-notice/");
    expect(privacy.getAttribute("target")).toBe("_blank");
    // Contact Us stays McKesson's own page, in a new tab.
    expect(
      within(nav)
        .getByRole("link", { name: /Contact Us/ })
        .getAttribute("target"),
    ).toBe("_blank");
  });
});
