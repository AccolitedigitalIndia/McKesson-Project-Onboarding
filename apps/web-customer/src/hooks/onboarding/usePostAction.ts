import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { InternalActionRequest, OnboardingStatusResponse } from "@mckesson/api-types";
import { postInternalAction, type ApiError } from "../../services/onboardingApi";
import { onboardingKeys } from "./queryKeys";

interface PostActionVariables {
  submissionId: string;
  body: InternalActionRequest;
}

export type UsePostActionResult = ReturnType<typeof usePostAction>;

// M1.5 internal reviewer action mutation. The action endpoint returns the
// post-action OnboardingStatusResponse, so we seed the status cache with
// the response (Option 3) instead of forcing a refetch — saves a roundtrip
// and avoids a brief stale-data flicker on the Execution Hub poll.
//
// Customer query is invalidated to surface any side-effect changes the
// backend may apply (e.g. risk-score adjustments after override_warning).
export function usePostAction() {
  const queryClient = useQueryClient();

  return useMutation<OnboardingStatusResponse, ApiError, PostActionVariables>({
    mutationFn: ({ submissionId, body }) => postInternalAction(submissionId, body),
    onSuccess: (response, variables) => {
      queryClient.setQueryData(onboardingKeys.status(variables.submissionId), response);
      queryClient.invalidateQueries({
        queryKey: onboardingKeys.customer(response.customerId),
      });
    },
  });
}
