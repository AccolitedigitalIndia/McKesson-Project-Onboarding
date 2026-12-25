import { useIsFetching, useIsMutating } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useFastForwardFrozen } from "../../lib/consoleFreeze";
import { REFRESH_AGAIN_MS, useConsoleKey } from "../../lib/wfConsoleApi";

/** The longest the screen stays frozen: a call that hangs must not lock the page for good. */
const MAX_FREEZE_MS = 15_000;

/** Freezes the console (a spinner over the whole page) from the moment the person does an action
 *  until the action has been answered and the screen has refreshed itself, including the second
 *  refresh the page makes a moment later (the controller takes a while to answer an event). */
export function BusyOverlay() {
  const base = useConsoleKey();
  const fastForward = useFastForwardFrozen();
  const mutating = useIsMutating();
  const fetching = useIsFetching({ queryKey: base });
  const [frozen, setFrozen] = useState(false);
  const [settled, setSettled] = useState(true);
  // Counts the actions started. The cap gives up on the actions started so far: a later action
  // (the count is higher) freezes the page again, even while an earlier one still hangs.
  const starts = useRef(0);
  const previous = useRef(0);
  const [gaveUpAt, setGaveUpAt] = useState<number | null>(null);

  useEffect(() => {
    if (mutating > previous.current) starts.current += mutating - previous.current;
    previous.current = mutating;
  }, [mutating]);

  // An action started: freeze. It ended: wait for the second refresh to have been made.
  useEffect(() => {
    if (mutating > 0) {
      if (gaveUpAt === starts.current) return;
      setFrozen(true);
      setSettled(false);
      return;
    }
    if (!frozen) return;
    const timer = setTimeout(() => setSettled(true), REFRESH_AGAIN_MS + 250);
    return () => clearTimeout(timer);
  }, [mutating, frozen, gaveUpAt]);

  // Ready: the action is over, the second refresh was made and nothing is loading any more.
  useEffect(() => {
    if (frozen && settled && mutating === 0 && fetching === 0) setFrozen(false);
  }, [frozen, settled, mutating, fetching]);

  // Never frozen for longer than MAX_FREEZE_MS, whatever is still loading.
  useEffect(() => {
    if (!frozen) return;
    const timer = setTimeout(() => {
      setGaveUpAt(starts.current);
      setFrozen(false);
    }, MAX_FREEZE_MS);
    return () => clearTimeout(timer);
  }, [frozen]);

  if (!frozen || fastForward) return null;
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
