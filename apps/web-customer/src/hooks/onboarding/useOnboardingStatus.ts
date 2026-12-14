import type { Query } from "@tanstack/react-query";
import type { OnboardingStatusResponse } from "@mckesson/api-types";
import { useOnboardingStatusQuery } from "../useOnboardingQueries";

type StatusOptions = {
  refetchInterval?:
    | number
    | false
    | ((query: Query<OnboardingStatusResponse>) => number | false | undefined);
  enabled?: boolean;
};

export function useOnboardingStatus(onboardingId: string, options?: StatusOptions) {
  return useOnboardingStatusQuery(onboardingId, options);
}
