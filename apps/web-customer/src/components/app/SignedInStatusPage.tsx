// Author: Mehzabeen Malik
//
// The app's logo and signed-in header (account, notifications, Sign out) on
// @mckesson/ui's StatusPage (Figma "UI - Sign In and Create Account", 2533:3995):
// every full-page message to a signed-in user (no customer linked, an error,
// page not found).

import { StatusPage, type StatusPageProps } from "@mckesson/ui";
import { useSignedInHeader } from "../../hooks/useSignedInHeader";

export function SignedInStatusPage(
  props: Omit<StatusPageProps, "logo" | "account" | "notifications" | "accountMenu">,
) {
  return (
    <StatusPage
      logo={{ src: "/mckesson-logo.svg", alt: "McKesson" }}
      {...useSignedInHeader()}
      {...props}
    />
  );
}
