import { getInitials, type AuthUser } from "@onboard/auth";
import type { AccountSummary } from "@onboard/ui";
import { useEffect, useState } from "react";
import { authProvider } from "../auth";

/** The header's account: name, and `detail` (the role) or else the email. None until known. */
export function useAccountSummary(detail?: string): AccountSummary | undefined {
  const [user, setUser] = useState<AuthUser | null>(null);
  useEffect(() => {
    let current = true;
    void authProvider.getUser().then((u) => {
      if (current) setUser(u);
    });
    return () => {
      current = false;
    };
  }, []);
  if (!user) return undefined;
  return {
    initials: getInitials(user),
    name: user.name ?? user.email ?? "",
    detail: detail ?? (user.name ? user.email : undefined),
  };
}
