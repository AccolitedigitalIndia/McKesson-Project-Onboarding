import { STAFF_ROLES, staffRolesIn, type StaffAccess } from "@mckesson/api-types";
import { isQueueRole, type QueueRole } from "./roles";

// Where a signed-in staff member lands, and the address of each role's dashboard.
//
// The roles come from GET /api/access (`access.roles`): the role names an administrator gave the
// person in the portal's own tables. Nothing here is hard-coded per person and nothing is read
// from the sign-in token, so when the real data is behind /api/access this file does not change.
//
//   /internal/dashboard          one address for every role: the dashboard of the role the person
//                                works in (`access.current_role`, kept by the server with the
//                                session: the highest-priority role until they switch)
//   /                            after sign-in: the same decision
//
// No role is in an address or a request. The role switcher saves the choice with PUT /api/me/view.

/** The roles with a dashboard that this person holds, in dashboard order (the first is theirs
 * by default). */
export function queueRolesOf(access: StaffAccess): QueueRole[] {
  return access.status === "granted" ? staffRolesIn(access.roles).filter(isQueueRole) : [];
}

/** The role whose dashboard the person works in: the one the server says (`current_role`) when
 * they still hold it, else their first role in priority order. Null when they have no dashboard. */
export function currentRoleOf(access: StaffAccess): QueueRole | null {
  const held = queueRolesOf(access);
  return held.find((role) => role === access.current_role) ?? held[0] ?? null;
}

export type Landing = { to: "/internal/admin" } | { to: "/internal/dashboard" };

/** Where someone with granted access goes when no page was asked for: the dashboard (of the role
 * they work in); an administrator with no dashboard role goes to Admin settings; anyone else (a
 * role this app has no dashboard for yet) gets the "no queue" page, on the dashboard address. */
export function landingFor(access: StaffAccess): Landing {
  if (currentRoleOf(access)) return { to: "/internal/dashboard" };
  if (access.roles.includes(STAFF_ROLES.admin)) return { to: "/internal/admin" };
  return { to: "/internal/dashboard" };
}
