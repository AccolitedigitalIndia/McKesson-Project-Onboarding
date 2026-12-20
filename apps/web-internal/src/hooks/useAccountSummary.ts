import { getInitials } from "@mckesson/auth";
import type { AccountSummary } from "@mckesson/ui";
import { useQuery } from "@tanstack/react-query";
import { authProvider } from "../auth";

/** The header's account: name, and `detail` (the role) or else the email. None until known. */
export function useAccountSummary(detail?: string): AccountSummary | undefined {
  // Read through TanStack Query like every other piece of server state. It belongs to the
  // session: the cache is cleared on sign-out and when the session ends.
  const { data: user } = useQuery({
    queryKey: ["staff", "me"],
    queryFn: () => authProvider.getUser(),
    staleTime: Number.POSITIVE_INFINITY,
  });
  if (!user) return undefined;
  return {
    initials: getInitials(user),
    name: user.name ?? user.email ?? "",
    detail: detail ?? (user.name ? user.email : undefined),
  };
}
