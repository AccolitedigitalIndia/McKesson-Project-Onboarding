import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../../services/onboardingApi";

// `run` reports a 429 and the statuses the screen listed itself, and recovers from the rest. The
// router and the recovery lookup are replaced.
const recover = vi.fn();
vi.mock("../useSignin", () => ({ useGoToStep: () => ({ goToStep: vi.fn(), recover }) }));

import { useStepAction } from "../useStepAction";

const ok = { step: "password" } as never;

describe("useStepAction", () => {
  beforeEach(() => recover.mockReset());

  it("returns the result of a call that works", async () => {
    const { result } = renderHook(() => useStepAction());

    const outcome = await act(() => result.current.run(async () => ok));

    expect(outcome).toEqual({ kind: "result", result: ok });
    expect(recover).not.toHaveBeenCalled();
  });

  it("reports a 429 as rate limited, without recovering", async () => {
    const { result } = renderHook(() => useStepAction());

    const outcome = await act(() =>
      result.current.run(async () => {
        throw new ApiError(429);
      }),
    );

    expect(outcome).toEqual({ kind: "rate_limited" });
    expect(recover).not.toHaveBeenCalled();
  });

  it("reports a status the screen listed as inline, without recovering", async () => {
    const { result } = renderHook(() => useStepAction());

    const outcome = await act(() =>
      result.current.run(async () => {
        throw new ApiError(422);
      }, [422]),
    );

    expect(outcome).toEqual({ kind: "inline", status: 422 });
    expect(recover).not.toHaveBeenCalled();
  });

  it("recovers from a status the screen did not list", async () => {
    const { result } = renderHook(() => useStepAction());

    const outcome = await act(() =>
      result.current.run(async () => {
        throw new ApiError(500);
      }, [422]),
    );

    expect(outcome).toEqual({ kind: "recovered" });
    expect(recover).toHaveBeenCalledTimes(1);
  });

  it("recovers from a failure that is not an ApiError, even for an inline status", async () => {
    const { result } = renderHook(() => useStepAction());

    const outcome = await act(() =>
      result.current.run(async () => {
        throw new TypeError("Failed to fetch");
      }, [422]),
    );

    expect(outcome).toEqual({ kind: "recovered" });
  });
});
