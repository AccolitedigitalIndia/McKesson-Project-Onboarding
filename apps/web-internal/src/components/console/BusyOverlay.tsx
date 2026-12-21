import { useIsFetching, useIsMutating } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { REFRESH_AGAIN_MS, useConsoleKey } from "../../lib/wfConsoleApi";

/** Freezes the console (a spinner over the whole page) from the moment the person does an action
 *  until the action has been answered and the screen has refreshed itself, including the second
 *  refresh the page makes a moment later (the controller takes a while to answer an event). */
export function BusyOverlay() {
  const base = useConsoleKey();
  const mutating = useIsMutating();
  const fetching = useIsFetching({ queryKey: base });
  const [frozen, setFrozen] = useState(false);
  const [settled, setSettled] = useState(true);

  // An action started: freeze. It ended: wait for the second refresh to have been made.
  useEffect(() => {
    if (mutating > 0) {
      setFrozen(true);
      setSettled(false);
      return;
    }
    if (!frozen) return;
    const timer = setTimeout(() => setSettled(true), REFRESH_AGAIN_MS + 250);
    return () => clearTimeout(timer);
  }, [mutating, frozen]);

  // Ready: the action is over, the second refresh was made and nothing is loading any more.
  useEffect(() => {
    if (frozen && settled && mutating === 0 && fetching === 0) setFrozen(false);
  }, [frozen, settled, mutating, fetching]);

  if (!frozen) return null;
  return (
    <div
      role="status"
      aria-live="polite"
      aria-busy="true"
      className="fixed inset-0 z-50 flex cursor-wait flex-col items-center justify-center gap-3 bg-white/70"
    >
      <div
        aria-hidden="true"
        className="border-slate-40 size-10 animate-spin rounded-full border-4 border-t-sky-700"
      />
      <span className="text-slate text-sm font-semibold">
        Working... the screen refreshes itself
      </span>
    </div>
  );
}
