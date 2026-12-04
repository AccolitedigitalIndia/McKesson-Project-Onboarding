import {
  STAFF_ROLE_LABELS,
  STAFF_ROLES,
  StaffAccessSchema,
  type StaffAccess,
  type StaffRole,
} from "@onboard/api-types";
import { API_PATHS } from "@onboard/api-types";
import { queryClient } from "./queryClient";

export type { StaffAccess, StaffAccessStatus as AccessStatus, StaffRole } from "@onboard/api-types";
export { STAFF_ROLE_LABELS, STAFF_ROLES };

export const ACCESS_QUERY_KEY = ["staff", "access"] as const;

export class AccessError extends Error {
  constructor(readonly status: number) {
    super(`HTTP ${status}`);
  }
}

async function fetchAccess(): Promise<StaffAccess> {
  const res = await fetch(API_PATHS.staffAccess, { credentials: "include" });
  if (!res.ok) throw new AccessError(res.status);
  return StaffAccessSchema.parse(await res.json());
}

// Route guards call this. Access is re-read when older than 30 seconds (and
// always when `fresh`), so a role granted or revoked in Okta takes effect
// without signing out. The server still enforces every API call.
export function loadAccess({ fresh = false }: { fresh?: boolean } = {}): Promise<StaffAccess> {
  return queryClient.fetchQuery({
    queryKey: ACCESS_QUERY_KEY,
    queryFn: fetchAccess,
    staleTime: fresh ? 0 : 30_000,
  });
}

export function forgetAccess(): void {
  queryClient.removeQueries({ queryKey: ACCESS_QUERY_KEY });
}

export function hasRole(access: StaffAccess, role: StaffRole): boolean {
  return access.status === "granted" && access.roles.includes(role);
}

// The role whose Command Center dashboard the user lands on (the server picks it).
export function primaryRole(access: StaffAccess): StaffRole | null {
  return access.status === "granted" ? access.primaryRole : null;
}
