import { WEB_ENV, type MeResponse } from "@onboard/api-types";
import { ApiError, fetchMe } from "../services/onboardingApi";
import { queryClient } from "./queryClient";

export const ME_QUERY_KEY = ["me"] as const;

// The signed-in user's linked customer, from GET /me. Cached for the session
// (queryClient is cleared on sign-out). Resolves to null only in mock-auth
// local dev when the API has no customer directory (HTTP 503, i.e. no
// DATABASE_URL) — callers then keep the old unscoped demo behavior. The
// fallback applies to mock auth, and to Okta only on the Vite dev server
// (import.meta.env.DEV is false in production builds, so a deployed 503 stays
// a real error).
export async function loadMe(): Promise<MeResponse | null> {
  try {
    return await queryClient.ensureQueryData({
      queryKey: ME_QUERY_KEY,
      queryFn: fetchMe,
      staleTime: Infinity,
    });
  } catch (err) {
    const fallbackAllowed = WEB_ENV.authProvider !== "bff" || import.meta.env.DEV;
    if (err instanceof ApiError && err.status === 503 && fallbackAllowed) {
      return null;
    }
    throw err;
  }
}
