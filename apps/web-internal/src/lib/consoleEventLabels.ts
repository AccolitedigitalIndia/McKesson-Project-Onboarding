/** The tab's own name for an outside event of the walkthrough, by the runner's event type, so the tester sees
 *  the playback page's wording next to the type on the "Play an event" card. */
const EVENT_LABELS: Record<string, string> = {
  "salesforce.account.number_returned": "Event: shell account number received (E03)",
  "portal.customer.signed_in": "Customer activates: Okta sign-in event (E05)",
  "workflow.timer.s02_reminder.due": "48 hours pass with no activation (timer)",
  "okta.invitation.bounced": "Okta event: the invitation email bounced",
  "salesforce.pricing.approved":
    "Salesforce E04: approved pricing received, or marked complete in Salesforce",
};

/** The tab's wording for an event type, or null for an event the tab does not show as an outside event. */
export function tabEventLabel(eventType: string): string | null {
  return EVENT_LABELS[eventType] ?? null;
}

/** The tab step each outside event belongs to (`ext(id, step, ...)` of the playback page). */
const EVENT_TAB_STEP: Record<string, number> = {
  "salesforce.account.number_returned": 1,
  "portal.customer.signed_in": 2,
  "workflow.timer.s02_reminder.due": 2,
  "okta.invitation.bounced": 2,
  "salesforce.pricing.approved": 4,
};

export interface OutsideEventState {
  eventType: string;
  label: string;
  tabStep: number;
  ready: boolean;
}

/** Every outside event the tab shows, with whether the case is waiting for it now (ready to fire) or not. */
export function outsideEventStates(waitedFor: readonly string[]): OutsideEventState[] {
  const waiting = new Set(waitedFor);
  return Object.keys(EVENT_LABELS).map((eventType) => ({
    eventType,
    label: EVENT_LABELS[eventType],
    tabStep: EVENT_TAB_STEP[eventType],
    ready: waiting.has(eventType),
  }));
}
