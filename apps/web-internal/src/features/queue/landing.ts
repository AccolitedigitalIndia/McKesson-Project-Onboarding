import { STAFF_ROLES, staffRolesIn, type StaffAccess } from "@onboard/api-types";
import { isQueueRole, type QueueRole } from "./roles";

// Where a signed-in staff member lands, and the address of each role's dashboard.
//
// The roles come from GET /api/access (`access.roles`): the role names an administrator gave the
// person in the portal's own tables. Nothing here is hard-coded per person and nothing is read
// from the sign-in token, so when the real data is behind /api/access this file does not change.
//
//   /internal/dashboard/<role>   one address per role, e.g. /internal/dashboard/sales-account-manager
//   /internal/dashboard          no role named: goes to the person's first role
//   /                            after sign-in: the same decision

/** The dashboard address segment of a role: "onboarding.team_lead" -> "onboarding-team-lead". */
export function roleSlug(role: QueueRole): string {
  return role.replace(/[._]/g, "-");
}

/** The role a dashboard address names, or null when it names none. */
export function roleFromSlug(slug: string, roles: readonly QueueRole[]): QueueRole | null {
  return roles.find((role) => roleSlug(role) === slug) ?? null;
}

/** The roles with a dashboard that this person holds, in dashboard order (the first is theirs
 * by default). */
export function queueRolesOf(access: StaffAccess): QueueRole[] {
  return access.status === "granted" ? staffRolesIn(access.roles).filter(isQueueRole) : [];
}

export type Landing =
  | { to: "/internal/dashboard/$role"; params: { role: string } }
  | { to: "/internal/admin" }
  | { to: "/internal/dashboard" };

/** Where someone with granted access goes when no page was asked for: their first role's
 * dashboard; an administrator with no dashboard role goes to Admin settings; anyone else (a role
 * this app has no dashboard for yet) gets the "no queue" page. */
export function landingFor(access: StaffAccess): Landing {
  const [first] = queueRolesOf(access);
  if (first) return { to: "/internal/dashboard/$role", params: { role: roleSlug(first) } };
  if (access.roles.includes(STAFF_ROLES.admin)) return { to: "/internal/admin" };
  return { to: "/internal/dashboard" };
}
