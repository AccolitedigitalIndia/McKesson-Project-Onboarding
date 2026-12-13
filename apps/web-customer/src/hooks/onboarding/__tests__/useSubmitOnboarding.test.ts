import { describe, expect, it, vi, beforeEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { createElement } from "react";
import type { SubmitRequest, SubmitResponse } from "@mckesson/api-types";
import { useSubmitOnboarding } from "../useSubmitOnboarding";
import { onboardingKeys } from "../queryKeys";
import { ApiError, submitOnboarding } from "../../../services/onboardingApi";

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
    submitOnboarding: vi.fn(),
  };
});

const mockedSubmit = vi.mocked(submitOnboarding);

interface HarnessOptions {
  client: QueryClient;
}

function makeWrapper({ client }: HarnessOptions) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client }, children);
  };
}

function newClient() {
  return new QueryClient({ defaultOptions: { mutations: { retry: 0 } } });
}

const REQUEST: SubmitRequest = { customerId: "cust-patel-ophthalmology" };
const RESPONSE: SubmitResponse = {
  submissionId: "sub-42",
  customerId: "cust-patel-ophthalmology",
  submittedAt: "2026-04-27T00:00:00Z",
  statusUrl: "/onboarding/sub-42/status",
  executionHubUrl: "/onboarding/execution-hub?id=sub-42",
};

describe("useSubmitOnboarding", () => {
  beforeEach(() => {
    mockedSubmit.mockReset();
  });

  it("returns the SubmitResponse on success", async () => {
    mockedSubmit.mockResolvedValueOnce(RESPONSE);
    const client = newClient();
    const { result } = renderHook(() => useSubmitOnboarding(), {
      wrapper: makeWrapper({ client }),
    });

    result.current.mutate(REQUEST);

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    // TanStack Query v5 passes a context object as the second arg; assert
    // only that the variables we forwarded landed correctly.
    expect(mockedSubmit.mock.calls[0]?.[0]).toEqual(REQUEST);
    expect(result.current.data).toEqual(RESPONSE);
  });

  it("invalidates the onboarding-status query on success", async () => {
    mockedSubmit.mockResolvedValueOnce(RESPONSE);
    const client = newClient();
    const invalidateSpy = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => useSubmitOnboarding(), {
      wrapper: makeWrapper({ client }),
    });

    result.current.mutate(REQUEST);

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: onboardingKeys.status("sub-42"),
    });
  });

  it("forwards invite-email fields to the service and surfaces emailSendStatus", async () => {
    const responseWithEmail: SubmitResponse = {
      ...RESPONSE,
      emailSendStatus: "sent",
    };
    mockedSubmit.mockResolvedValueOnce(responseWithEmail);
    const client = newClient();
    const { result } = renderHook(() => useSubmitOnboarding(), {
      wrapper: makeWrapper({ client }),
    });

    const requestWithEmail: SubmitRequest = {
      ...REQUEST,
      recipientEmail: "owen.berry@bounteous.com",
      emailSubject: "Welcome to McKesson",
      emailBody: "Body of the invite.",
    };
    result.current.mutate(requestWithEmail);

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockedSubmit.mock.calls[0]?.[0]).toEqual(requestWithEmail);
    expect(result.current.data?.emailSendStatus).toBe("sent");
  });

  it("surfaces ApiError on the mutation's error field and does not invalidate", async () => {
    mockedSubmit.mockRejectedValueOnce(new ApiError(500, "boom"));
    const client = newClient();
    const invalidateSpy = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => useSubmitOnboarding(), {
      wrapper: makeWrapper({ client }),
    });

    result.current.mutate(REQUEST);

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error).toBeInstanceOf(ApiError);
    expect(result.current.error?.status).toBe(500);
    expect(invalidateSpy).not.toHaveBeenCalled();
  });
});
