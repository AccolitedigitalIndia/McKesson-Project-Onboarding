import { useEffect } from "react";
import { useCustomerQuery } from "../useOnboardingQueries";
import { useOnboardingDraft } from "../../store/onboardingDraft";

export function useCustomer(customerId: string) {
  const query = useCustomerQuery(customerId);
  const { state, dispatch } = useOnboardingDraft();

  useEffect(() => {
    if (query.data && !state.hasStarted) {
      dispatch({ type: "SET_STARTED" });
    }
  }, [query.data, state.hasStarted, dispatch]);

  return query;
}
