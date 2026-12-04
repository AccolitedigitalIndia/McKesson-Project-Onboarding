import { ApiError } from "../services/onboardingApi";

// A 403 from any API call means the server refused this user (Epic E5): the app shows the
// access-denied screen with the reference to quote, wherever the call came from. The router
// registers how to get there (this file cannot import it: the router imports the query client).
type Handler = (reference: string | undefined) => void;

let handler: Handler | null = null;
let unauthorizedHandler: (() => void) | null = null;

export function setAccessDeniedHandler(next: Handler | null): void {
  handler = next;
}

// A 401 from any API call means the session is gone (idle, expired, or ended by a sign-in
// elsewhere). The router registers how to send the user back to sign in.
export function setUnauthorizedHandler(next: (() => void) | null): void {
  unauthorizedHandler = next;
}

export function isUnauthorized(error: unknown): error is ApiError {
  return error instanceof ApiError && error.status === 401;
}

export function isAccessDenied(error: unknown): error is ApiError {
  return error instanceof ApiError && error.status === 403;
}

/** Called for every failed query and mutation; only a 401 or a 403 does anything. */
export function handleApiError(error: unknown): void {
  if (isAccessDenied(error)) handler?.(error.reference);
  else if (isUnauthorized(error)) unauthorizedHandler?.();
}
