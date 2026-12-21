// Author: Mehzabeen Malik
//
// ButtonLink and TextLink inside a real TanStack Router: hrefs resolve,
// clicks navigate, and `disabled` stops navigation.

import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeAll, describe, expect, it } from "vitest";
import { ButtonLink, SideNavLink, TextLink, UnauthFooter } from "../src";

beforeAll(() => {
  // The router restores scroll on navigation; jsdom has no scrolling.
  window.scrollTo = () => {};
});

function renderWithRouter(home: () => React.ReactNode) {
  const rootRoute = createRootRoute({ component: () => <Outlet /> });
  const routes = [
    createRoute({ getParentRoute: () => rootRoute, path: "/", component: home }),
    createRoute({
      getParentRoute: () => rootRoute,
      path: "/onboarding",
      component: () => <h1>Onboarding</h1>,
    }),
  ];
  const router = createRouter({
    routeTree: rootRoute.addChildren(routes),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  render(<RouterProvider router={router} />);
  return router;
}

describe("ButtonLink", () => {
  it("resolves `to` into an href, keeps the button styles and navigates on click", async () => {
    const router = renderWithRouter(() => (
      <ButtonLink to="/onboarding" chevron="right">
        Start
      </ButtonLink>
    ));
    const link = await screen.findByRole("link", { name: "Start" });
    expect(link.getAttribute("href")).toBe("/onboarding");
    expect(link.className).toContain("bg-(--button-primary-bg)");

    await act(async () => {
      fireEvent.click(link);
    });
    expect(await screen.findByRole("heading", { name: "Onboarding" })).toBeTruthy();
    expect(router.state.location.pathname).toBe("/onboarding");
  });

  it("does not navigate when disabled", async () => {
    const router = renderWithRouter(() => (
      <ButtonLink to="/onboarding" disabled>
        Start
      </ButtonLink>
    ));
    const link = await screen.findByRole("link", { name: "Start" });
    expect(link.hasAttribute("href")).toBe(false);
    expect(link.getAttribute("aria-disabled")).toBe("true");
    await act(async () => {
      fireEvent.click(link);
    });
    expect(router.state.location.pathname).toBe("/");
  });
});

describe("TextLink", () => {
  it("resolves `to` into an href with the link styles", async () => {
    renderWithRouter(() => (
      <TextLink to="/onboarding" variant="secondary">
        Onboarding
      </TextLink>
    ));
    const link = await screen.findByRole("link", { name: "Onboarding" });
    expect(link.getAttribute("href")).toBe("/onboarding");
    expect(link.className).toContain("--link-secondary-font-size");
  });
});

describe("SideNavLink", () => {
  it("resolves `to` into an href and marks the page that is open", async () => {
    renderWithRouter(() => (
      <>
        <SideNavLink to="/" active count={2}>
          Overview
        </SideNavLink>
        <SideNavLink to="/onboarding">Tasks</SideNavLink>
      </>
    ));
    const open = await screen.findByRole("link", { name: /Overview/ });
    expect(open.getAttribute("href")).toBe("/");
    expect(open.getAttribute("aria-current")).toBe("page");
    expect(open.textContent).toContain("2");
    const other = screen.getByRole("link", { name: /Tasks/ });
    expect(other.getAttribute("href")).toBe("/onboarding");
    expect(other.getAttribute("aria-current")).toBeNull();
  });
});

describe("UnauthFooter", () => {
  it("navigates in the app for `to` links and opens `href` links in a new tab", async () => {
    const router = renderWithRouter(() => (
      <UnauthFooter
        copyright="©2026"
        links={[
          { to: "/onboarding", label: "Terms of Use" },
          { href: "https://example.com/contact", label: "Contact Us" },
        ]}
      />
    ));
    const terms = await screen.findByRole("link", { name: "Terms of Use" });
    expect(terms.getAttribute("href")).toBe("/onboarding");
    expect(terms.hasAttribute("target")).toBe(false);
    expect(screen.getByRole("link", { name: /Contact Us/ }).getAttribute("target")).toBe("_blank");

    await act(async () => {
      fireEvent.click(terms);
    });
    expect(router.state.location.pathname).toBe("/onboarding");
  });
});
