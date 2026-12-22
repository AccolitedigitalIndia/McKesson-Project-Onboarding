import type { QueueRole } from "./roles";
import type { QueueSearch } from "./search";

// Where a case was opened from, so coming back to the dashboard (the case page's back link or
// the browser's Back) shows it as it was left: the same tab, filters, search, sort and view
// (the address), the same page of the list and the same scroll position.
//
// Held in memory for this browser tab only: a reload starts the dashboard fresh.

export interface QueuePlace {
  role: QueueRole;
  search: QueueSearch;
  page: number;
  scrollY: number;
}

let place: QueuePlace | null = null;
let onCase = false;

/** The dashboard says where it is (on every change while it is on screen). */
export function rememberQueue(next: QueuePlace): void {
  place = next;
}

/** The dashboard's last known place, for the case page's back link. */
export function lastQueue(): QueuePlace | null {
  return place;
}

/** A case page is on screen: the next visit to the same dashboard view is a return. */
export function noteCaseOpened(): void {
  onCase = true;
}

const same = (a: QueueSearch, b: QueueSearch) => JSON.stringify(a) === JSON.stringify(b);

/** For a dashboard that is opening: where the person was in this view, if they are coming back
 * to it from a case; otherwise null. Reads only, so it is safe to call while rendering. */
export function returningTo(role: QueueRole, search: QueueSearch): QueuePlace | null {
  return onCase && place !== null && place.role === role && same(place.search, search)
    ? place
    : null;
}

/** The dashboard is on screen again: the return, if there was one, is used up. */
export function endReturn(): void {
  onCase = false;
}

/** Forget everything: on sign-out, and between tests. */
export function resetReturn(): void {
  place = null;
  onCase = false;
}
