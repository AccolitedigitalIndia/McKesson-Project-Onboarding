// Author: Mehzabeen Malik

import type { MeResponse } from "@mckesson/api-types";
import type { AppHeaderProps, AccountSummary } from "@mckesson/ui";
import { useQueryClient } from "@tanstack/react-query";
import { APP_SHELL } from "../content/signinCopy";
import { authProvider } from "../lib/auth";
import { ME_QUERY_KEY } from "../lib/me";
import { useCurrentUser } from "./useCurrentUser";

// Who is signed in, for the signed-in header (AppHeader): the user's name,
// then their customer (from /me, when it is already loaded and linked) or else
// their email. None when signed out.
export function useAccountSummary(): AccountSummary | undefined {
  const { user, initials, displayName } = useCurrentUser();
  const me = useQueryClient().getQueryData<MeResponse | null>(ME_QUERY_KEY);
  if (!user) return undefined;
  const detail = (me?.linked && me.customerName) || user.email || undefined;
  return { initials, name: displayName, detail };
}

// Everything the signed-in header needs besides the logo: the account, the
// notifications button and the account menu (Sign out). Only once someone is
// signed in. Notifications aren't built yet: the button is there as designed
// and opens nothing.
export function useSignedInHeader(): Pick<
  AppHeaderProps,
  "account" | "notifications" | "accountMenu"
> {
  const account = useAccountSummary();
  if (!account) return {};
  return {
    account,
    notifications: { label: APP_SHELL.notifications },
    accountMenu: [{ label: APP_SHELL.signOut, onSelect: () => void authProvider.signOut() }],
  };
}
