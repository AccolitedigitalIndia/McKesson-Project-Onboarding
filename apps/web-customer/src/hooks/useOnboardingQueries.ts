import { useMutation, useQuery } from "@tanstack/react-query";
import type { Query } from "@tanstack/react-query";
import type { Archetype, OnboardingStatusResponse } from "@mckesson/api-types";
import { onboardingKeys } from "./onboarding/queryKeys";
import {
  fetchBrokerAccreditation,
  fetchBrokerCredit,
  fetchBrokerDea,
  fetchCustomer,
  fetchDocumentStatus,
  fetchInsights,
  fetchOnboardingStatus,
  fetchRequirementsConfig,
  fetchValidation,
  saveOnboardingDraft,
  submitOnboarding,
  uploadDocument,
} from "../services/onboardingApi";
export const queryKeys = {
  customer: (id: string) => ["customer", id] as const,
  validation: (customerId: string) => ["validation", customerId] as const,
  requirementsConfig: (archetype: Archetype) => ["requirementsConfig", archetype] as const,
  insights: (customerId: string) => ["insights", customerId] as const,
  documentStatus: (uploadId: string) => ["documentStatus", uploadId] as const,
  brokerDea: (license: string) => ["brokerDea", license] as const,
  brokerAccreditation: (npi: string) => ["brokerAccreditation", npi] as const,
  brokerCredit: (taxId: string) => ["brokerCredit", taxId] as const,
};

export function useCustomerQuery(customerId: string) {
  return useQuery({
    queryKey: queryKeys.customer(customerId),
    queryFn: () => fetchCustomer(customerId),
    staleTime: 60_000,
    enabled: !!customerId,
  });
}

export function useValidationQuery(customerId: string) {
  return useQuery({
    queryKey: queryKeys.validation(customerId),
    queryFn: () => fetchValidation(customerId),
    staleTime: 30_000,
    enabled: !!customerId,
  });
}

export function useRequirementsConfigQuery(archetype: Archetype) {
  return useQuery({
    queryKey: queryKeys.requirementsConfig(archetype),
    queryFn: () => fetchRequirementsConfig(archetype),
    staleTime: 300_000,
    enabled: !!archetype,
  });
}

export function useInsightsQuery(customerId: string) {
  return useQuery({
    queryKey: queryKeys.insights(customerId),
    queryFn: () => fetchInsights(customerId),
    staleTime: 60_000,
    enabled: !!customerId,
  });
}

type StatusQueryOptions = {
  refetchInterval?:
    | number
    | false
    | ((query: Query<OnboardingStatusResponse>) => number | false | undefined);
  enabled?: boolean;
};

// staleTime is intentionally low — F1.9 uses this hook with refetchInterval for polling.
// queryKey and queryFn are not overridable to prevent cache identity breakage.
export function useOnboardingStatusQuery(onboardingId: string, options?: StatusQueryOptions) {
  return useQuery({
    queryKey: onboardingKeys.status(onboardingId),
    queryFn: () => fetchOnboardingStatus(onboardingId),
    staleTime: 5_000,
    enabled: options?.enabled !== undefined ? options.enabled : !!onboardingId,
    ...(options?.refetchInterval !== undefined ? { refetchInterval: options.refetchInterval } : {}),
  });
}

// staleTime is intentionally low — I1.3's useDocumentUpload adds refetchInterval for polling.
export function useDocumentStatusQuery(uploadId: string) {
  return useQuery({
    queryKey: queryKeys.documentStatus(uploadId),
    queryFn: () => fetchDocumentStatus(uploadId),
    staleTime: 2_000,
    enabled: !!uploadId,
  });
}

export function useBrokerDeaQuery(license: string) {
  return useQuery({
    queryKey: queryKeys.brokerDea(license),
    queryFn: () => fetchBrokerDea(license),
    staleTime: 300_000,
    enabled: !!license,
  });
}

export function useBrokerAccreditationQuery(npi: string) {
  return useQuery({
    queryKey: queryKeys.brokerAccreditation(npi),
    queryFn: () => fetchBrokerAccreditation(npi),
    staleTime: 300_000,
    enabled: !!npi,
  });
}

export function useBrokerCreditQuery(taxId: string) {
  return useQuery({
    queryKey: queryKeys.brokerCredit(taxId),
    queryFn: () => fetchBrokerCredit(taxId),
    staleTime: 300_000,
    enabled: !!taxId,
  });
}

// Mutations intentionally have no onSuccess side-effects — callers (route components)
// control navigation and store dispatch so this hook stays decoupled from context.

export function useSaveDraftMutation() {
  return useMutation({ mutationFn: saveOnboardingDraft });
}

export function useSubmitOnboardingMutation() {
  return useMutation({ mutationFn: submitOnboarding });
}

export function useUploadDocumentMutation() {
  return useMutation({
    mutationFn: ({ file, customerId }: { file: File; customerId: string }) =>
      uploadDocument(file, customerId),
  });
}
