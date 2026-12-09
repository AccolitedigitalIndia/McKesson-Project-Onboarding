import { MutationCache, QueryCache, QueryClient } from "@tanstack/react-query";

// One query client for the staff app. A 401 from any call means the session is over (signed
// out elsewhere, or the server's idle timeout): everything cached belongs to that session, so
// it is dropped at once and the person is sent to sign in. Nothing of one person's queue or
// notifications can then be shown to the next person on the same browser, and no "Retry" is
// left on screen for a call that can no longer succeed.

type Handler = () => void;

let onExpired: Handler = () => window.location.assign("/login");

/** Where to go when the session has ended (default: load /login, which starts sign-in). */
export function setSessionExpiredHandler(handler: Handler): void {
  onExpired = handler;
}

const isUnauthorized = (error: unknown): boolean =>
  typeof error === "object" &&
  error !== null &&
  "status" in error &&
  (error as { status: unknown }).status === 401;

let expiring = false;

function sessionExpired(error: unknown): void {
  if (!isUnauthorized(error) || expiring) return;
  expiring = true;
  // After the caches have finished handling this error: clearing inside the callback would
  // drop the query that is still reporting it.
  queueMicrotask(() => {
    queryClient.clear();
    expiring = false;
    onExpired();
  });
}

export const queryClient = new QueryClient({
  queryCache: new QueryCache({ onError: sessionExpired }),
  mutationCache: new MutationCache({ onError: sessionExpired }),
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
});
