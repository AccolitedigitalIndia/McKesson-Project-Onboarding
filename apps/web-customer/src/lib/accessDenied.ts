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

/**
 * Query or mutation meta for calls made before the user is signed in (sign-in, activation,
 * recovery): a 403 there is a refused step or a failed Origin check, not a signed-in
 * user hitting a forbidden resource, so the screen handles it instead of /access-denied.
 */
export const SKIP_ACCESS_DENIED = { skipAccessDenied: true } as const;

function optedOut(item: { meta?: Record<string, unknown> }): boolean {
  return item.meta?.skipAccessDenied === true;
}

/** The query cache's onError: like handleApiError, unless the query opted out. */
export function handleQueryError(error: unknown, query: { meta?: Record<string, unknown> }): void {
  if (optedOut(query)) return;
  handleApiError(error);
}

/** The mutation cache's onError: like handleApiError, unless the mutation opted out. */
export function handleMutationError(
  error: unknown,
  _variables: unknown,
  _context: unknown,
  mutation: { meta?: Record<string, unknown> },
): void {
  if (optedOut(mutation)) return;
  handleApiError(error);
}
