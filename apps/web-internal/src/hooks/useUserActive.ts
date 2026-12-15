import { useEffect, useState } from "react";

const EVENTS = ["pointerdown", "keydown", "wheel", "touchstart"] as const;

/** True while the person has used the page (a click, a key, a scroll) within `windowMs`.
 *
 * Background polling uses it: every API call counts as activity for the server's idle timeout,
 * so a page that polled for ever would keep an unattended session alive. Polling runs only
 * while this is true, so the last poll comes at most one interval after the last real use and
 * the session then goes idle as it would with no page open. */
export function useUserActive(windowMs: number): boolean {
  const [active, setActive] = useState(true);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const arm = () => {
      clearTimeout(timer);
      timer = setTimeout(() => setActive(false), windowMs);
    };
    const onUse = () => {
      setActive(true);
      arm();
    };
    arm();
    for (const e of EVENTS) document.addEventListener(e, onUse, { passive: true, capture: true });
    return () => {
      clearTimeout(timer);
      for (const e of EVENTS) document.removeEventListener(e, onUse, { capture: true });
    };
  }, [windowMs]);
  return active;
}
