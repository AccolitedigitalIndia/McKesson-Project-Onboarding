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
