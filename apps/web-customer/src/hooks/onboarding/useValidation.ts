import { useValidationQuery } from "../useOnboardingQueries";

export function useValidation(customerId: string) {
  return useValidationQuery(customerId);
}
