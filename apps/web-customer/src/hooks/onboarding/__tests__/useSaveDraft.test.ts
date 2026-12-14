import { describe, expect, it, vi, beforeEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { createElement } from "react";
import type { SaveRequest, SaveResponse } from "@mckesson/api-types";
import { useSaveDraft } from "../useSaveDraft";
import { ApiError, saveOnboardingDraft } from "../../../services/onboardingApi";

// Don't importActual: services/onboardingApi.ts transitively imports the
// auth/supabase chain (not present in test env). Stub the surface the hook
// uses instead, including a minimal ApiError that satisfies `instanceof`.
vi.mock("../../../services/onboardingApi", () => {
  class ApiError extends Error {
    readonly status: number;
    constructor(status: number, message: string) {
      super(message);
      this.name = "ApiError";
      this.status = status;
    }
  }
  return {
    ApiError,
    saveOnboardingDraft: vi.fn(),
  };
});

const mockedSave = vi.mocked(saveOnboardingDraft);

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: 0 } } });
  return createElement(QueryClientProvider, { client }, children);
}

const REQUEST: SaveRequest = {
  customerId: "cust-patel-ophthalmology",
  step: "verify",
  data: { tone: "energetic" },
};

const RESPONSE: SaveResponse = {
  customerId: "cust-patel-ophthalmology",
  currentStep: "verify",
  updatedAt: "2026-04-27T00:00:00Z",
  exceptionResolutions: [],
};

describe("useSaveDraft", () => {
  beforeEach(() => {
    mockedSave.mockReset();
  });

  it("returns the SaveResponse on success", async () => {
    mockedSave.mockResolvedValueOnce(RESPONSE);
    const { result } = renderHook(() => useSaveDraft(), { wrapper });

    result.current.mutate(REQUEST);

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    // TanStack Query v5 passes a context object as the second arg; assert
    // only that the variables we forwarded landed correctly.
    expect(mockedSave.mock.calls[0]?.[0]).toEqual(REQUEST);
    expect(result.current.data).toEqual(RESPONSE);
  });

  it("surfaces ApiError on the mutation's error field without throwing", async () => {
    mockedSave.mockRejectedValueOnce(new ApiError(503, "Service Unavailable"));
    const { result } = renderHook(() => useSaveDraft(), { wrapper });

    result.current.mutate(REQUEST);

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error).toBeInstanceOf(ApiError);
    expect(result.current.error?.status).toBe(503);
  });
});
