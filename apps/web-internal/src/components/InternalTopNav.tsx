import { STAFF_ROLE_LABELS, type StaffRole } from "@mckesson/api-types";
import { AppHeader } from "@mckesson/ui";
import { useNavigate } from "@tanstack/react-router";
import { authProvider } from "../auth";
import { ADMIN_SETTINGS, SIGN_OUT, TEST_CONSOLE } from "../content/staffCopy";
import { useHeaderNotifications } from "../features/notifications/useHeaderNotifications";
import { useAccountSummary } from "../hooks/useAccountSummary";
import { canUseWfConsole, hasRole, STAFF_ROLES, useAccess } from "../lib/access";
import { wfConsoleEnabled } from "../lib/consoleFlag";

// The staff app's signed-in header: the design system's AppHeader on Blue · 10 (Figma
// "UI – Dashboard" Nav, 2326:59112): the logo, the notifications bell and the account. The
// account opens Sign out, Admin settings (portal administrator only) and the Workflow Test
// Console (staff who may use it).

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
  // The Workflow Test Console (dev and QA builds, VITE_WF_CONSOLE=true): only for staff who may use it; the server re-checks.
  const showConsole = wfConsoleEnabled() && access !== undefined && canUseWfConsole(access);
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
              ...(showConsole
                ? [
                    {
                      label: TEST_CONSOLE,
                      onSelect: () => void navigate({ to: "/internal/admin/console" }),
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
