import { STAFF_ROLE_LABELS, type StaffRole } from "@mckesson/api-types";
import { AppHeader } from "@mckesson/ui";
import { useNavigate } from "@tanstack/react-router";
import { authProvider } from "../auth";
import { ADMIN_SETTINGS, SIGN_OUT } from "../content/staffCopy";
import { useHeaderNotifications } from "../features/notifications/useHeaderNotifications";
import { useAccountSummary } from "../hooks/useAccountSummary";
import { hasRole, STAFF_ROLES, useAccess } from "../lib/access";

// The staff app's signed-in header: the design system's AppHeader on Blue · 10 (Figma
// "UI – Dashboard" Nav, 2326:59112): the logo, the notifications bell and the account. The
// account opens Sign out and, for the portal administrator only, Admin settings.

/** `role`: the dashboard's role. Shows the bell with that role's notifications and the role
 * under the user's name. `plain`: the same header on white with a rule under it, for a page
 * with a rail (case details, Figma "UI – case details"). */
export function InternalTopNav({
  role,
  plain = false,
}: { role?: StaffRole; plain?: boolean } = {}) {
  const navigate = useNavigate();
  const account = useAccountSummary(role ? STAFF_ROLE_LABELS[role] : undefined);
  const notifications = useHeaderNotifications(role ?? null);
  const access = useAccess();
  const isAdmin = access !== undefined && hasRole(access, STAFF_ROLES.admin);
  return (
    <AppHeader
      tone={plain ? "white" : "tinted"}
      divider={plain}
      logo={{ src: "/mckesson-logo.svg", alt: "McKesson" }}
      account={account}
      notifications={role ? notifications : undefined}
      accountMenu={
        account
          ? [
              ...(isAdmin
                ? [
                    {
                      label: ADMIN_SETTINGS.title,
                      onSelect: () => void navigate({ to: "/internal/admin" }),
                    },
                  ]
                : []),
              { label: SIGN_OUT, onSelect: () => void authProvider.signOut() },
            ]
          : undefined
      }
    />
  );
}
