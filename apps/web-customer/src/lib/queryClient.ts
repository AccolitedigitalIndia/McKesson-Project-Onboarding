import { MutationCache, QueryCache, QueryClient } from "@tanstack/react-query";
import { ApiError } from "../services/onboardingApi";
import { handleMutationError, handleQueryError } from "./accessDenied";

export const queryClient = new QueryClient({
  // A 403 anywhere sends the user to the access-denied screen (lib/accessDenied.ts),
  // except from queries and mutations marked SKIP_ACCESS_DENIED (the sign-in screens).
  queryCache: new QueryCache({ onError: handleQueryError }),
  mutationCache: new MutationCache({ onError: handleMutationError }),
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      gcTime: 300_000,
      // Never retry client errors (4xx) — they won't succeed on a second attempt
      // and retrying 401/403 delays auth redirects. Retry once on 5xx/network errors.
      retry: (failureCount, error) =>
        !(error instanceof ApiError && error.status >= 400 && error.status < 500) &&
        failureCount < 1,
      refetchOnWindowFocus: false,
    },
    mutations: {
      retry: 0,
    },
  },
});
