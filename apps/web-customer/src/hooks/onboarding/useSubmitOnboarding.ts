import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { SubmitRequest, SubmitResponse } from "@mckesson/api-types";
import { submitOnboarding, type ApiError } from "../../services/onboardingApi";
import { onboardingKeys } from "./queryKeys";

export function useSubmitOnboarding() {
  const queryClient = useQueryClient();

  return useMutation<SubmitResponse, ApiError, SubmitRequest>({
    mutationFn: submitOnboarding,
    onSuccess: (response) => {
      // Execution Hub (F1.9) reads onboarding status; bust its cache so the
      // post-submit redirect lands on fresh data instead of a stale read.
      // The status endpoint is keyed by submissionId (see B1.6 route comment).
      queryClient.invalidateQueries({
        queryKey: onboardingKeys.status(response.submissionId),
      });
    },
  });
}
