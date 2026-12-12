import { API_PATHS } from "@mckesson/api-types";
import { createSessionMonitor, type SessionMonitor, type SessionState } from "@mckesson/auth";
import { useEffect, useRef, useState } from "react";

const INITIAL: SessionState = { phase: "active", secondsLeft: Number.POSITIVE_INFINITY };

// Follows the server session's idle timeout (see createSessionMonitor) and
// calls `onExpired` once when it ends. `enabled` is false while signed out.
export function useSessionTimeout(enabled: boolean, onExpired: () => void) {
  const [state, setState] = useState<SessionState>(INITIAL);
  const monitorRef = useRef<SessionMonitor | null>(null);
  const expiredRef = useRef(onExpired);
  useEffect(() => {
    expiredRef.current = onExpired;
  }, [onExpired]);

  useEffect(() => {
    if (!enabled) return;
    let fired = false;
    const monitor = createSessionMonitor({
      sessionPath: API_PATHS.authSession,
      extendPath: API_PATHS.authSessionExtend,
      onChange: (next) => {
        setState(next);
        if (next.phase === "expired" && !fired) {
          fired = true;
          expiredRef.current();
        }
      },
    });
    monitorRef.current = monitor;
    monitor.start();
    const onVisible = () => {
      if (document.visibilityState === "visible") void monitor.refresh();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      monitor.stop();
      monitorRef.current = null;
      setState(INITIAL);
    };
  }, [enabled]);

  return {
    state,
    stayActive: (): Promise<boolean> => monitorRef.current?.stayActive() ?? Promise.resolve(false),
  };
}
