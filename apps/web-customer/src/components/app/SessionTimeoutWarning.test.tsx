import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SessionTimeoutWarning } from "./SessionTimeoutWarning";

describe("SessionTimeoutWarning (1.9a)", () => {
  it("shows the countdown and focuses Stay signed in", () => {
    render(<SessionTimeoutWarning secondsLeft={287} onStay={vi.fn()} onSignOut={vi.fn()} />);
    expect(screen.getByText("04:47")).toBeTruthy();
    expect(document.activeElement?.textContent).toBe("Stay signed in");
  });

  it("tells screen readers the time left in rounded words", () => {
    render(<SessionTimeoutWarning secondsLeft={287} onStay={vi.fn()} onSignOut={vi.fn()} />);
    expect(screen.getByRole("status").textContent).toBe("about 5 minutes remaining");
  });

  it("Escape keeps the session instead of just hiding the warning", () => {
    const onStay = vi.fn(async () => true);
    const { container } = render(
      <SessionTimeoutWarning secondsLeft={120} onStay={onStay} onSignOut={vi.fn()} />,
    );
    fireEvent(container.querySelector("dialog")!, new Event("cancel", { cancelable: true }));
    expect(onStay).toHaveBeenCalledOnce();
  });

  it("says so when staying signed in fails", async () => {
    render(
      <SessionTimeoutWarning secondsLeft={120} onStay={async () => false} onSignOut={vi.fn()} />,
    );
    fireEvent.click(screen.getByText("Stay signed in"));
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
  });

  it("Sign out now signs out", () => {
    const onSignOut = vi.fn();
    render(<SessionTimeoutWarning secondsLeft={120} onStay={vi.fn()} onSignOut={onSignOut} />);
    fireEvent.click(screen.getByText("Sign out now"));
    expect(onSignOut).toHaveBeenCalledOnce();
  });
});
