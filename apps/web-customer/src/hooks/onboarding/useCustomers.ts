import { useQuery } from "@tanstack/react-query";
import type { CustomerProfile } from "@mckesson/api-types";
import { fetchCustomers } from "../../services/onboardingApi";

export function useCustomers() {
  return useQuery<CustomerProfile[]>({
    queryKey: ["customers"],
    queryFn: fetchCustomers,
  });
}
