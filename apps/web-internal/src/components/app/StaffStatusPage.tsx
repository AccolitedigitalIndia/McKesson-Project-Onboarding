// Author: Mehzabeen Malik
//
// The staff app's full-page messages (1.6, 1.7, 1.8, errors, page not found)
// on @mckesson/ui's StatusPage (Figma "UI - Sign In and Create Account",
// 2533:3995): the signed-in header (2535:4111) and the card.

import { StatusPage, type StatusPageProps } from "@mckesson/ui";
import { authProvider } from "../../auth";
import { useAccountSummary } from "../../hooks/useAccountSummary";
import { NOTIFICATIONS, SIGN_OUT } from "../../content/staffCopy";

export function StaffStatusPage(
  props: Omit<StatusPageProps, "logo" | "account" | "notifications" | "accountMenu">,
) {
  const account = useAccountSummary();
  return (
    <StatusPage
      logo={{ src: "/mckesson-logo.svg", alt: "McKesson" }}
      account={account}
      // Notifications aren't built yet: the button is there as designed and opens nothing.
      notifications={account ? { label: NOTIFICATIONS } : undefined}
      accountMenu={
        account ? [{ label: SIGN_OUT, onSelect: () => void authProvider.signOut() }] : undefined
      }
      {...props}
    />
  );
}
