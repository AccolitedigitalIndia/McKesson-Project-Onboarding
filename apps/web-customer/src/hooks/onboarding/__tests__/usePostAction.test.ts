import { describe, expect, it, vi, beforeEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { createElement } from "react";
import type { InternalActionRequest, OnboardingStatusResponse } from "@mckesson/api-types";
import { usePostAction } from "../usePostAction";
import { onboardingKeys } from "../queryKeys";
import { ApiError, postInternalAction } from "../../../services/onboardingApi";

// Mirror the useSubmitOnboarding pattern: don't importActual the service —
// it transitively pulls in the auth/supabase chain. Stub the surface and
// re-declare ApiError so `instanceof` works on the rejection path.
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
    postInternalAction: vi.fn(),
  };
});

const mockedPost = vi.mocked(postInternalAction);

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

const SUBMISSION_ID = "sub-42";
const APPROVE_BODY: InternalActionRequest = { actionType: "approve", note: null };
const RESPONSE: OnboardingStatusResponse = {
  submissionId: SUBMISSION_ID,
  customerId: "cust-patel-ophthalmology",
  currentStage: "activated",
  stages: [
    { id: "queued", label: "Queued", status: "complete" },
    { id: "broker_checks", label: "Broker checks", status: "complete" },
    { id: "compliance_review", label: "Compliance review", status: "complete" },
    { id: "account_provisioning", label: "Account provisioning", status: "complete" },
    { id: "activated", label: "Activated", status: "complete" },
  ],
  submittedAt: "2026-04-27T00:00:00Z",
  completedAt: "2026-04-27T00:05:00Z",
};

describe("usePostAction", () => {
  beforeEach(() => {
    mockedPost.mockReset();
  });

  it("returns the OnboardingStatusResponse on success", async () => {
    mockedPost.mockResolvedValueOnce(RESPONSE);
    const client = newClient();
    const { result } = renderHook(() => usePostAction(), {
      wrapper: makeWrapper({ client }),
    });

    result.current.mutate({ submissionId: SUBMISSION_ID, body: APPROVE_BODY });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockedPost.mock.calls[0]?.[0]).toBe(SUBMISSION_ID);
    expect(mockedPost.mock.calls[0]?.[1]).toEqual(APPROVE_BODY);
    expect(result.current.data).toEqual(RESPONSE);
  });

  it("seeds the onboarding-status cache with the response (no refetch)", async () => {
    mockedPost.mockResolvedValueOnce(RESPONSE);
    const client = newClient();
    const setSpy = vi.spyOn(client, "setQueryData");
    const { result } = renderHook(() => usePostAction(), {
      wrapper: makeWrapper({ client }),
    });

    result.current.mutate({ submissionId: SUBMISSION_ID, body: APPROVE_BODY });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(setSpy).toHaveBeenCalledWith(onboardingKeys.status(SUBMISSION_ID), RESPONSE);
    expect(client.getQueryData(onboardingKeys.status(SUBMISSION_ID))).toEqual(RESPONSE);
  });

  it("invalidates the customer query keyed off the response.customerId", async () => {
    mockedPost.mockResolvedValueOnce(RESPONSE);
    const client = newClient();
    const invalidateSpy = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => usePostAction(), {
      wrapper: makeWrapper({ client }),
    });

    result.current.mutate({ submissionId: SUBMISSION_ID, body: APPROVE_BODY });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: onboardingKeys.customer(RESPONSE.customerId),
    });
  });

  it("surfaces ApiError on the mutation's error field and does not touch caches", async () => {
    mockedPost.mockRejectedValueOnce(new ApiError(409, "Submission is already approved"));
    const client = newClient();
    const setSpy = vi.spyOn(client, "setQueryData");
    const invalidateSpy = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => usePostAction(), {
      wrapper: makeWrapper({ client }),
    });

    result.current.mutate({ submissionId: SUBMISSION_ID, body: APPROVE_BODY });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error).toBeInstanceOf(ApiError);
    expect(result.current.error?.status).toBe(409);
    expect(setSpy).not.toHaveBeenCalled();
    expect(invalidateSpy).not.toHaveBeenCalled();
  });
});
