import { describe, expect, it } from "vitest";
import { tabEventLabel, outsideEventStates } from "../lib/consoleEventLabels";

describe("the tab's names for the outside events", () => {
  it("words each outside event of the walkthrough as the tab words it", () => {
    expect(tabEventLabel("salesforce.pricing.approved")).toContain("E04");
    expect(tabEventLabel("portal.customer.signed_in")).toContain("E05");
    expect(tabEventLabel("salesforce.account.number_returned")).toContain("E03");
    expect(tabEventLabel("okta.invitation.bounced")).toContain("bounced");
    expect(tabEventLabel("workflow.timer.s02_reminder.due")).toContain("48 hours");
  });

  it("has no label for an event the tab does not show", () => {
    expect(tabEventLabel("command_center.credit.reviewed")).toBeNull();
  });
});

describe("outsideEventStates", () => {
  it("marks an event ready only when the case waits for it", () => {
    const states = outsideEventStates(["portal.customer.signed_in"]);
    expect(states.find((s) => s.eventType === "portal.customer.signed_in")?.ready).toBe(true);
    expect(states.find((s) => s.eventType === "okta.invitation.bounced")?.ready).toBe(false);
    expect(states.every((s) => s.tabStep > 0)).toBe(true);
  });
});
