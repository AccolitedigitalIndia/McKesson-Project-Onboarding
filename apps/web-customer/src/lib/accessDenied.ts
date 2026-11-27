import { ApiError } from "../services/onboardingApi";

// A 403 from any API call means the server refused this user (Epic E5): the app shows the
// access-denied screen with the reference to quote, wherever the call came from. The router
// registers how to get there (this file cannot import it: the router imports the query client).
type Handler = (reference: string | undefined) => void;

let handler: Handler | null = null;

export function setAccessDeniedHandler(next: Handler | null): void {
  handler = next;
}

export function isAccessDenied(error: unknown): error is ApiError {
  return error instanceof ApiError && error.status === 403;
}

/** Called for every failed query and mutation; only a 403 does anything. */
export function handleApiError(error: unknown): void {
  if (isAccessDenied(error)) handler?.(error.reference);
}
