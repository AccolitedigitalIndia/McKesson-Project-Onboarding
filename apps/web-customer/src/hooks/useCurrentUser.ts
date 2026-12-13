import { useQuery } from "@tanstack/react-query";
import { getInitials } from "@mckesson/auth";
import { authProvider } from "../lib/auth";

// Identity of the signed-in user for display (avatar initials, labels).
// The query cache is cleared on sign-out, so it never leaks across users.
export function useCurrentUser() {
  const { data: user } = useQuery({
    queryKey: ["currentUser"],
    queryFn: () => authProvider.getUser(),
    staleTime: Infinity,
  });
  return {
    user: user ?? null,
    initials: getInitials(user),
    displayName: user?.name ?? user?.email ?? "User",
  };
}
