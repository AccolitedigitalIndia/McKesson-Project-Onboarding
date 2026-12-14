import type { MeResponse } from "@mckesson/api-types";
import { ApiError, fetchMe } from "../services/onboardingApi";
import { queryClient } from "./queryClient";

export const ME_QUERY_KEY = ["me"] as const;

// The signed-in user's linked customer, from GET /me. Cached for the session
// (queryClient is cleared on sign-out). Resolves to null only on the Vite dev
// server when the API has no customer directory (HTTP 503, i.e. no
// DATABASE_URL) — callers then keep the old unscoped demo behavior.
// import.meta.env.DEV is false in production builds, so a deployed 503 stays a
// real error.
export async function loadMe(): Promise<MeResponse | null> {
  try {
    return await queryClient.ensureQueryData({
      queryKey: ME_QUERY_KEY,
      queryFn: fetchMe,
      staleTime: Infinity,
    });
  } catch (err) {
    if (err instanceof ApiError && err.status === 503 && import.meta.env.DEV) {
      return null;
    }
    throw err;
  }
}
