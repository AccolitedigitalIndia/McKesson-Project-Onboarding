import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useEffect, useRef } from "react";
import { forgetAccess } from "../../lib/access";
import { useAccess } from "../../lib/useAccess";
import {
  CONSOLE_KEY,
  cancelRefreshSoon,
  isUnauthorized,
  setConsoleOpen,
  setUnauthorizedHandler,
} from "../../lib/wfConsoleApi";

/**
 * Ties the console's cache to the signed-in person:
 * - a 401 from any console call (query or mutation) drops the console data and the access data
 *   and sends the person to sign in again, once;
 * - the console data is removed when the person changes (from one known person to another) and
 *   when the page really closes, so another person on the same browser never sees it, and a
 *   pending refresh does not outlive the page.
 *
 * The removal on close is deferred by a tick and cancelled by a re-mount: React StrictMode runs
 * mount, cleanup, mount in development, and that must not delete the probe query mid-fetch.
 */
export function useConsoleSession(): void {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const access = useAccess();
  const subject = access.data?.email ?? "";

  // Kept in refs: a new `navigate` identity re-subscribes below and must not redirect twice.
  const leaving = useRef(false);
  const navigateRef = useRef(navigate);
  navigateRef.current = navigate;

  useEffect(() => {
    // The page is (again) open: a redirect is possible again, and a finished send may refresh.
    leaving.current = false;
    setConsoleOpen(queryClient, true);
    const toSignIn = (error: unknown) => {
      if (leaving.current || !isUnauthorized(error)) return;
      leaving.current = true;
      queryClient.removeQueries({ queryKey: CONSOLE_KEY });
      forgetAccess();
      void navigateRef.current({ to: "/login" });
    };
    setUnauthorizedHandler(queryClient, toSignIn);
    const stopQueries = queryClient.getQueryCache().subscribe((event) => {
      if (event.type === "updated" && event.action.type === "error") toSignIn(event.action.error);
    });
    const stopMutations = queryClient.getMutationCache().subscribe((event) => {
      if (event.type === "updated" && event.action.type === "error") toSignIn(event.action.error);
    });
    return () => {
      stopQueries();
      stopMutations();
      setUnauthorizedHandler(queryClient, undefined);
    };
  }, [queryClient]);

  // The person changed: the first known person is kept, an empty value (the access data is
  // reloading) is ignored, and only a switch to a different person drops the data.
  const known = useRef("");
  useEffect(() => {
    if (!subject) return;
    if (known.current && known.current !== subject) {
      queryClient.removeQueries({ queryKey: CONSOLE_KEY });
    }
    known.current = subject;
  }, [queryClient, subject]);

  // The page closes (a real unmount, not a StrictMode re-mount).
  const closing = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    if (closing.current !== null) {
      clearTimeout(closing.current);
      closing.current = null;
    }
    return () => {
      closing.current = setTimeout(() => {
        closing.current = null;
        setConsoleOpen(queryClient, false);
        cancelRefreshSoon(queryClient);
        queryClient.removeQueries({ queryKey: CONSOLE_KEY });
      }, 0);
    };
  }, [queryClient]);
}
