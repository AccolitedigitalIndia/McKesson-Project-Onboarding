import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LOCKED_SCREEN } from "../../../content/signinCopy";

// The screen needs neither a router nor the layout chrome.
vi.mock("@tanstack/react-router", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-router")>()),
  useNavigate: () => vi.fn(),
}));
vi.mock("../../../components/signin/SignInLayout", () => ({
  SignInLayout: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

import { Route } from "../locked";

const LockedScreen = Route.options.component as () => React.JSX.Element;

describe("Account locked (3.5)", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("shows the unlock path: reset your password, or contact support", () => {
    render(<LockedScreen />);

    expect(screen.getByRole("heading", { name: LOCKED_SCREEN.title })).toBeTruthy();
    expect(screen.getByRole("button", { name: LOCKED_SCREEN.resetPassword })).toBeTruthy();
    expect(screen.getByText(LOCKED_SCREEN.contactSupport)).toBeTruthy();
  });

  it("does not promise an automatic unlock unless one is configured", () => {
    render(<LockedScreen />);

    expect(screen.queryByText(/lock lifts by itself/i)).toBeNull();
  });

  it("says when the lock lifts by itself, once configured", () => {
    vi.stubEnv("VITE_LOCKOUT_AUTO_UNLOCK_MINUTES", "15");
    render(<LockedScreen />);

    expect(screen.getByText(LOCKED_SCREEN.autoUnlock(15))).toBeTruthy();
    expect(screen.getByText(/after 15 minutes/)).toBeTruthy();
  });

  it.each(["0", "-5", "abc", "1.5", "99999"])("ignores the setting %s", (value) => {
    vi.stubEnv("VITE_LOCKOUT_AUTO_UNLOCK_MINUTES", value);
    render(<LockedScreen />);

    expect(screen.queryByText(/lock lifts by itself/i)).toBeNull();
  });
});
