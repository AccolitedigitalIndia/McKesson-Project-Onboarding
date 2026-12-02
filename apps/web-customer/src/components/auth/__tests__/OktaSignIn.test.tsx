import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const routeSignIn = vi.fn();

vi.mock("../../../services/onboardingApi", async () => {
  class ApiError extends Error {
    readonly status: number;
    constructor(status: number) {
      super(`HTTP ${status}`);
      this.status = status;
    }
  }
  return { ApiError, routeSignIn: (email: string) => routeSignIn(email) };
});

import { ApiError } from "../../../services/onboardingApi";
import { OktaSignIn, signInErrorMessage, withLoginHint } from "../OktaSignIn";

const assign = vi.fn();

beforeEach(() => {
  routeSignIn.mockReset();
  assign.mockReset();
  vi.stubGlobal("location", { ...window.location, assign });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function submit(email: string) {
  render(<OktaSignIn />);
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: email } });
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
}

describe("OktaSignIn", () => {
  it("sends a staff email to the login URL the backend returns", async () => {
    routeSignIn.mockResolvedValue({
      audience: "staff",
      login_url: "http://localhost:5174/auth/login",
    });

    submit("  someone@mckesson.com ");

    await waitFor(() =>
      expect(assign).toHaveBeenCalledWith(
        "http://localhost:5174/auth/login?login_hint=someone%40mckesson.com",
      ),
    );
    expect(routeSignIn).toHaveBeenCalledWith("someone@mckesson.com");
  });

  it("sends a customer email to the same-origin login", async () => {
    routeSignIn.mockResolvedValue({ audience: "customer", login_url: "/auth/login" });

    submit("dr.patel@patelretina.example");

    await waitFor(() =>
      expect(assign).toHaveBeenCalledWith("/auth/login?login_hint=dr.patel%40patelretina.example"),
    );
  });

  it("shows a message and does not navigate when routing fails", async () => {
    routeSignIn.mockRejectedValue(new ApiError(429));

    submit("a@x.example");

    expect((await screen.findByRole("alert")).textContent).toMatch(/too many attempts/i);
    expect(assign).not.toHaveBeenCalled();
  });
});

describe("signInErrorMessage", () => {
  it.each([
    [422, /valid email/i],
    [429, /too many/i],
    [503, /unavailable/i],
    [500, /couldn't start sign-in/i],
  ])("maps HTTP %i", (status, pattern) => {
    expect(signInErrorMessage(new ApiError(status))).toMatch(pattern);
  });

  it("falls back for non-API errors", () => {
    expect(signInErrorMessage(new Error("boom"))).toMatch(/couldn't start sign-in/i);
  });
});

describe("withLoginHint", () => {
  it("adds the email as an encoded query parameter", () => {
    expect(withLoginHint("/auth/login", "a+b@x.example")).toBe(
      "/auth/login?login_hint=a%2Bb%40x.example",
    );
  });

  it("appends to a URL that already has a query", () => {
    expect(withLoginHint("/auth/login?x=1", "a@x.example")).toBe(
      "/auth/login?x=1&login_hint=a%40x.example",
    );
  });
});
