// Author: Mehzabeen Malik
//
// /dev/status-page: the signed-in message page (StatusPage) as drawn in Figma
// 2533:3995, with sample account and copy. Development builds only.

import { Button, StatusPage, TextLink } from "@mckesson/ui";

export function StatusPageExample() {
  return (
    <StatusPage
      logo={{ src: "/mckesson-logo.svg", alt: "McKesson" }}
      account={{ initials: "DT", name: "Dr. Patel", detail: "Patel Ophthalmology" }}
      notifications={{ label: "Notifications" }}
      // The example's Sign out does nothing, so the page stays open.
      accountMenu={[{ label: "Sign out", onSelect: () => {} }]}
      title="You don't have permission to access McKesson OnBoard"
      description="You're signed in, but your account isn't part of the McKesson OnBoard access group. Contact IT Support to request access."
    >
      <Button fullWidth>Contact IT Support</Button>
      <TextLink to="/dev/design-system" hash="status-page" variant="secondary" chevron="right">
        Back to the design system
      </TextLink>
    </StatusPage>
  );
}

export default StatusPageExample;
