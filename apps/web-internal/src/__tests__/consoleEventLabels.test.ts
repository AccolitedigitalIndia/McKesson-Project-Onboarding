import { describe, expect, it } from "vitest";
import { tabEventLabel } from "../lib/consoleEventLabels";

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
