import { describe, expect, it } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { OnboardingDraftProvider, useOnboardingDraft } from "../onboardingDraft";

function wrapper({ children }: { children: ReactNode }) {
  return createElement(OnboardingDraftProvider, null, children);
}

describe("onboardingDraft — SET_RECIPIENT_EMAIL", () => {
  it("sets recipientEmail and marks the draft dirty", () => {
    const { result } = renderHook(() => useOnboardingDraft(), { wrapper });
    expect(result.current.state.recipientEmail).toBeUndefined();
    expect(result.current.state.isDirty).toBe(false);

    act(() => {
      result.current.dispatch({
        type: "SET_RECIPIENT_EMAIL",
        payload: "owen.berry@bounteous.com",
      });
    });

    expect(result.current.state.recipientEmail).toBe("owen.berry@bounteous.com");
    expect(result.current.state.isDirty).toBe(true);
  });

  it("clearing the override sets recipientEmail back to undefined", () => {
    const { result } = renderHook(() => useOnboardingDraft(), { wrapper });

    act(() => {
      result.current.dispatch({
        type: "SET_RECIPIENT_EMAIL",
        payload: "someone@example.org",
      });
    });
    expect(result.current.state.recipientEmail).toBe("someone@example.org");

    act(() => {
      result.current.dispatch({ type: "SET_RECIPIENT_EMAIL", payload: undefined });
    });
    expect(result.current.state.recipientEmail).toBeUndefined();
    // isDirty stays true — a clear is still a draft mutation.
    expect(result.current.state.isDirty).toBe(true);
  });

  it("RESET clears the recipientEmail override", () => {
    const { result } = renderHook(() => useOnboardingDraft(), { wrapper });

    act(() => {
      result.current.dispatch({
        type: "SET_RECIPIENT_EMAIL",
        payload: "owen.berry@bounteous.com",
      });
    });
    expect(result.current.state.recipientEmail).toBe("owen.berry@bounteous.com");

    act(() => {
      result.current.dispatch({ type: "RESET" });
    });
    expect(result.current.state.recipientEmail).toBeUndefined();
    expect(result.current.state.isDirty).toBe(false);
  });
});
