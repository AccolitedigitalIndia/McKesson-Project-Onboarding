import { useSyncExternalStore } from "react";

/** Whether the Fast forward owns the frozen screen: then the general "Working..." overlay stays away, so two
 *  spinners are never drawn over each other. */
let fastForwardFrozen = false;
const listeners = new Set<() => void>();

export function setFastForwardFrozen(value: boolean): void {
  if (fastForwardFrozen === value) return;
  fastForwardFrozen = value;
  listeners.forEach((listener) => listener());
}

export function useFastForwardFrozen(): boolean {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => fastForwardFrozen,
  );
}
