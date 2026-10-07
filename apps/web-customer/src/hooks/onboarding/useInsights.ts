import { useInsightsQuery } from "../useOnboardingQueries";

export function useInsights(customerId: string) {
  return useInsightsQuery(customerId);
}
