// Centralized TanStack Query keys for onboarding-related queries.
// Keeping keys here lets any hook invalidate another's cache without a
// circular import. Sibling hooks import from this file; do not inline key
// arrays in individual hook files.

export const onboardingKeys = {
  status: (onboardingId: string) => ["onboardingStatus", onboardingId] as const,
  documentStatus: (uploadId: string) => ["documentStatus", uploadId] as const,
  customer: (customerId: string) => ["customer", customerId] as const,
};
