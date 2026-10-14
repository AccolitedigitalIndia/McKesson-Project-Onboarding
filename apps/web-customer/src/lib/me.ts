import { WEB_ENV, type MeResponse } from "@lasso/api-types";
import { ApiError, fetchMe } from "../services/onboardingApi";
import { queryClient } from "./queryClient";

export const ME_QUERY_KEY = ["me"] as const;

// The signed-in user's linked customer, from GET /me. Cached for the session
// (queryClient is cleared on sign-out). Resolves to null only in mock-auth
// local dev when the API has no customer directory (HTTP 503) — callers then
// keep the old unscoped demo behavior. Under Okta a 503 is a real error.
export async function loadMe(): Promise<MeResponse | null> {
  try {
    return await queryClient.ensureQueryData({
      queryKey: ME_QUERY_KEY,
      queryFn: fetchMe,
      staleTime: Infinity,
    });
  } catch (err) {
    if (err instanceof ApiError && err.status === 503 && WEB_ENV.authProvider !== "okta") {
      return null;
    }
    throw err;
  }
}
