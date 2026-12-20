// Author: Mehzabeen Malik

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AppHeader, Button, StatusPage, TextButton } from "../src";

const LOGO = { src: "/logo.svg", alt: "McKesson" };
const ACCOUNT = { initials: "DT", name: "Dr. Patel", detail: "Patel Ophthalmology" };

describe("StatusPage", () => {
  it("shows the message as the h1 with its text and actions in the card", () => {
    render(
      <StatusPage
        logo={LOGO}
        account={ACCOUNT}
        title="You don't have permission to access McKesson OnBoard"
        description="Contact IT Support to request access."
      >
        <Button fullWidth>Contact IT Support</Button>
        <TextButton chevron="right">Sign out</TextButton>
      </StatusPage>,
    );
    const title = screen.getByRole("heading", { level: 1 });
    expect(title.textContent).toBe("You don't have permission to access McKesson OnBoard");
    expect(screen.getByText("Contact IT Support to request access.")).toBeTruthy();
    const main = screen.getByRole("main");
    expect(main.textContent).toContain("Sign out");
    expect(main.firstElementChild?.className).toContain("max-w-(--status-card-width)");
  });

  it("shows who is signed in, named for screen readers", () => {
    render(<StatusPage logo={LOGO} account={ACCOUNT} title="Something went wrong" />);
    const header = screen.getByRole("banner");
    expect(header.querySelector("img")?.getAttribute("alt")).toBe("McKesson");
    expect(header.textContent).toContain("DT");
    expect(header.textContent).toContain("Signed in as Dr. PatelPatel Ophthalmology");
  });

  it("leaves the account out when it isn't known", () => {
    render(<StatusPage logo={LOGO} title="Page not found" />);
    expect(screen.getByRole("banner").textContent).not.toContain("Signed in as");
  });

  it("has the notifications button when given, before the account", () => {
    const opened: string[] = [];
    render(
      <StatusPage
        logo={LOGO}
        account={ACCOUNT}
        notifications={{ label: "Notifications", onClick: () => opened.push("bell") }}
        title="Welcome back"
      />,
    );
    const bell = screen.getByRole("button", { name: "Notifications" });
    expect(bell.querySelector("svg")?.dataset.icon).toBe("Notifications");
    expect(bell.className).toContain("size-11");
    bell.click();
    expect(opened).toEqual(["bell"]);
    const right = bell.parentElement!.parentElement!; // the bell sits in a wrapper for its panel
    expect(right.lastElementChild?.textContent).toContain("Dr. Patel");
  });

  it("has no notifications button unless asked for", () => {
    render(<StatusPage logo={LOGO} account={ACCOUNT} title="Welcome back" />);
    expect(screen.queryByRole("button", { name: "Notifications" })).toBeNull();
  });
});

describe("AppHeader account menu", () => {
  function renderMenu(onSignOut = () => {}) {
    render(
      <>
        <AppHeader
          logo={LOGO}
          account={ACCOUNT}
          accountMenu={[
            { label: "Profile", onSelect: () => {} },
            { label: "Sign out", onSelect: onSignOut },
          ]}
        />
        <button type="button">Elsewhere</button>
      </>,
    );
    return screen.getByRole("button", { name: /Dr\. Patel/ });
  }

  it("opens from the account and focuses the first item", () => {
    const trigger = renderMenu();
    expect(trigger.getAttribute("aria-haspopup")).toBe("menu");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("menu")).toBeNull();
    fireEvent.click(trigger);
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("menu").id).toBe(trigger.getAttribute("aria-controls"));
    expect(document.activeElement?.textContent).toBe("Profile");
  });

  it("moves with the arrow keys and closes on Escape, back on the account", () => {
    const trigger = renderMenu();
    fireEvent.click(trigger);
    const menu = screen.getByRole("menu");
    fireEvent.keyDown(menu, { key: "ArrowDown" });
    expect(document.activeElement?.textContent).toBe("Sign out");
    fireEvent.keyDown(menu, { key: "ArrowDown" });
    expect(document.activeElement?.textContent).toBe("Profile");
    fireEvent.keyDown(menu, { key: "End" });
    expect(document.activeElement?.textContent).toBe("Sign out");
    fireEvent.keyDown(menu, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("runs the chosen item and closes", () => {
    const calls: string[] = [];
    const trigger = renderMenu(() => calls.push("sign out"));
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("menuitem", { name: "Sign out" }));
    expect(calls).toEqual(["sign out"]);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("closes on Tab with focus back on the account, so Tab moves on from there", () => {
    const trigger = renderMenu();
    fireEvent.click(trigger);
    expect(document.activeElement?.textContent).toBe("Profile");
    const tab = fireEvent.keyDown(screen.getByRole("menu"), { key: "Tab" });
    expect(tab).toBe(true); // not prevented: the browser's Tab still happens
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("closes on a click outside", () => {
    const trigger = renderMenu();
    fireEvent.click(trigger);
    fireEvent.pointerDown(screen.getByRole("button", { name: "Elsewhere" }));
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("is a plain account, not a button, without menu items", () => {
    render(<AppHeader logo={LOGO} account={ACCOUNT} />);
    expect(screen.queryByRole("button", { name: /Dr\. Patel/ })).toBeNull();
  });
});
