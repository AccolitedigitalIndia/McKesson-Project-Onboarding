import { test } from "../../support/fixtures";

// MPL-348 (E5-03) cases that cannot be automated yet. Each one waits on a build, a decision or
// something only a person can do, and shows as skipped with the reason, so every case of the
// workbook is in the suite. Remove a row (and write the test) when its reason goes away.
test.describe("customer invitation: waiting on a build or a decision", () => {
  const waiting: [string, string, string][] = [
    [
      "TC-3",
      "releasing a case in Sales Ops sends the invitation",
      "the Sales Ops release (E4-03, sprint S3) is not built; when the invitation is sent is not decided (OI-03)",
    ],
    [
      "TC-8",
      "an invitation not opened for 48 hours is flagged on the case",
      "the 48-hour flag belongs to the workflow feature; there is no case view or task yet (OI-08)",
    ],
    [
      "TC-11",
      "a specialist resends an invitation from the case",
      "the staff app has no case view or resend action (OI-18)",
    ],
    [
      "TC-12",
      "when Okta reports a bounced invitation, OnBoard records it against the person",
      "QA has no hook secret and no user-service to read the record; covered by the repo tests (apps/mckesson-onboard-bff-customer test_okta_events) until then (OI-10)",
    ],
    [
      "TC-14",
      "resending after a bounce clears the bounced mark",
      "needs the user-service record to read invitation_bounced_at; covered by the invitation-service unit tests until then",
    ],
    [
      "TC-16",
      "the case shows the bounce and the specialist is alerted",
      "no case view or alert exists; the alert design is open (OI-10)",
    ],
    [
      "TC-17",
      "invitation states on the case use the agreed list and show how long each has lasted",
      "no agreed state list and no audit framework yet (OI-11)",
    ],
    [
      "TC-18",
      "an external account with no sign-in for 90 days is marked inactive and not deleted",
      "the background job framework does not exist yet (OI-12)",
    ],
    [
      "TC-19",
      "an invitation to a free email address such as Gmail is accepted and sent",
      "needs a Gmail mailbox the QA team owns; an invitation sends a real email (OI-13)",
    ],
    [
      "TC-20",
      "the specialist can see the contact's email domain on the case",
      "no case view exists (OI-13)",
    ],
    [
      "TC-23",
      "only the roles allowed by the permission matrix can send or resend invitations",
      "the staff app and the signed-off permission matrix are not available (OI-18)",
    ],
    [
      "TC-24",
      "the invitation email follows the approved McKesson design",
      "the template is not applied; the free Okta cannot change it (MPL-1013 Rejected, MPL-977 To Do)",
    ],
  ];
  for (const [id, title, why] of waiting) {
    test(`[MPL348-${id}] ${title}`, async () => {
      test.fixme(true, why);
    });
  }
});
