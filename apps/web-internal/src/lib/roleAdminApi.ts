/**
 * Role administration (administrators only): who the staff are, which roles exist, who holds what,
 * and giving or taking a role. bff-internal passes these through to the user-service at
 * /api/admin/access/*, after checking `roles.manage`; the server decides, the page only asks.
 */

import {
  API_PATHS,
  AdminAccessErrorSchema,
  AdminPermissionPageSchema,
  AdminRoleAssignmentPageSchema,
  AdminRolePageSchema,
  AdminRolePermissionListSchema,
  AdminStaffPageSchema,
  type AdminRoleAssignment,
} from "@mckesson/api-types";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

// The most the service returns in one page.
export const PAGE_LIMIT = 100;

/** A refused or failed call: the HTTP status and, when the service gave one, its error code. */
export class RoleAdminError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | null,
  ) {
    super(`HTTP ${status}`);
  }
}

async function failure(response: Response): Promise<RoleAdminError> {
  let code: string | null = null;
  try {
    const parsed = AdminAccessErrorSchema.safeParse(await response.json());
    if (parsed.success) code = parsed.data.code;
  } catch {
    // No JSON body: the status alone says what happened.
  }
  return new RoleAdminError(response.status, code);
}

// Every page of a list, one after the other, until `total` is reached (or a page comes back empty):
// a list longer than the service's page size is never cut short.
async function getEvery<T extends { items: unknown[]; total: number }>(
  urlAt: (offset: number) => string,
  schema: { parse(data: unknown): T },
): Promise<T> {
  const first = await getPage(urlAt(0), schema);
  const items = [...first.items];
  while (items.length < first.total) {
    const next = await getPage(urlAt(items.length), schema);
    if (next.items.length === 0) break;
    items.push(...next.items);
  }
  return { ...first, items };
}

async function getPage<T>(url: string, schema: { parse(data: unknown): T }): Promise<T> {
  const response = await fetch(url, { credentials: "include" });
  if (!response.ok) throw await failure(response);
  return schema.parse(await response.json());
}

// Every assignments query (one person, or a page of people) starts with `assignments`, so one
// invalidation after a change refreshes the editor and the grid together.
export const ROLE_ADMIN_KEYS = {
  staffPage: (page: number, size: number, q: string) =>
    ["admin", "staff", "page", page, size, q] as const,
  roles: ["admin", "roles"] as const,
  permissions: ["admin", "permissions"] as const,
  rolePermissions: (roleUid: string) => ["admin", "role-permissions", roleUid] as const,
  assignmentsAll: ["admin", "assignments"] as const,
  assignments: (userUid: string) => ["admin", "assignments", userUid] as const,
  assignmentsOf: (userUids: string[]) => ["admin", "assignments", "of", ...userUids] as const,
};

// One page of the staff grid, optionally filtered on the server by `q` (part of a name or an
// email address). The previous result stays on screen while the next one loads.
export function useStaffPage(page: number, size: number, q = "") {
  const text = q.trim();
  return useQuery({
    queryKey: ROLE_ADMIN_KEYS.staffPage(page, size, text),
    placeholderData: keepPreviousData,
    queryFn: () =>
      getPage(
        `${API_PATHS.adminAccessStaff}?limit=${size}&offset=${page * size}` +
          (text ? `&q=${encodeURIComponent(text)}` : ""),
        AdminStaffPageSchema,
      ),
  });
}

// The roles held by several people, in as few calls as the service's page size allows (one, unless
// the people hold more than PAGE_LIMIT roles between them).
export function useAssignmentsOf(userUids: string[]) {
  return useQuery({
    queryKey: ROLE_ADMIN_KEYS.assignmentsOf(userUids),
    enabled: userUids.length > 0,
    // No placeholderData: the roles of the previous page belong to other people, and showing them
    // (or "No roles") for the new rows would be wrong while the real answer is on its way.
    queryFn: async () => {
      const who = userUids.map((uid) => `user_uid=${encodeURIComponent(uid)}`).join("&");
      const items: AdminRoleAssignment[] = [];
      for (;;) {
        const page = await getPage(
          `${API_PATHS.adminAccessAssignments}?${who}&limit=${PAGE_LIMIT}&offset=${items.length}`,
          AdminRoleAssignmentPageSchema,
        );
        items.push(...page.items);
        if (page.items.length === 0 || items.length >= page.total) return items;
      }
    },
  });
}

// Every role, inactive ones too: a person may still hold a role that was switched off, and the grid
// and the popup name it. Only active roles are offered for giving (the popup filters). Roles for
// customer contacts are listed by the service too; the page offers staff roles (internal) only.
export function useRoles() {
  return useQuery({
    queryKey: ROLE_ADMIN_KEYS.roles,
    queryFn: () =>
      getEvery(
        (offset) => `${API_PATHS.adminAccessRoles}?limit=${PAGE_LIMIT}&offset=${offset}`,
        AdminRolePageSchema,
      ),
  });
}

export function useAssignments(userUid: string | null) {
  return useQuery({
    queryKey: ROLE_ADMIN_KEYS.assignments(userUid ?? ""),
    enabled: userUid !== null,
    queryFn: () =>
      getEvery(
        (offset) =>
          `${API_PATHS.adminAccessAssignments}?user_uid=${encodeURIComponent(userUid ?? "")}` +
          `&limit=${PAGE_LIMIT}&offset=${offset}`,
        AdminRoleAssignmentPageSchema,
      ),
  });
}

// Gives the role in the default tenant (the service's default: Provider Solutions).
export function useAssignRole() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ userUid, roleUid }: { userUid: string; roleUid: string }) => {
      const response = await fetch(API_PATHS.adminAccessAssignments, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_uid: userUid, group_uid: roleUid }),
      });
      if (!response.ok) throw await failure(response);
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ROLE_ADMIN_KEYS.assignmentsAll }),
  });
}

export function useRevokeRole() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ assignmentUid }: { assignmentUid: string; userUid: string }) => {
      const response = await fetch(
        `${API_PATHS.adminAccessAssignments}/${encodeURIComponent(assignmentUid)}`,
        { method: "DELETE", credentials: "include" },
      );
      // 404: somebody removed it already, which is what was asked for.
      if (!response.ok && response.status !== 404) throw await failure(response);
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ROLE_ADMIN_KEYS.assignmentsAll }),
  });
}

// Every permission, inactive ones too (an inactive one can still be carried by a role).
export function usePermissions() {
  return useQuery({
    queryKey: ROLE_ADMIN_KEYS.permissions,
    queryFn: () =>
      getEvery(
        (offset) => `${API_PATHS.adminAccessPermissions}?limit=${PAGE_LIMIT}&offset=${offset}`,
        AdminPermissionPageSchema,
      ),
  });
}

// Adds a permission. The code is fixed afterwards; the service answers 409 for a code that exists.
// Every change to a permission or a role carries the reason for it: the service refuses one without
// (422) and keeps the reason in the audit record (MPL-1184).
export function useCreatePermission() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      code,
      description,
      reason,
    }: {
      code: string;
      description: string;
      reason: string;
    }) => {
      const response = await fetch(API_PATHS.adminAccessPermissions, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code, description: description || null, reason }),
      });
      if (!response.ok) throw await failure(response);
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ROLE_ADMIN_KEYS.permissions }),
  });
}

// Switches a permission on or off (it is never deleted from here: a role may still carry it).
export function useSetPermissionActive() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      uid,
      isActive,
      reason,
    }: {
      uid: string;
      isActive: boolean;
      reason: string;
    }) => {
      const response = await fetch(
        `${API_PATHS.adminAccessPermissions}/${encodeURIComponent(uid)}`,
        {
          method: "PATCH",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ is_active: isActive, reason }),
        },
      );
      if (!response.ok) throw await failure(response);
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ROLE_ADMIN_KEYS.permissions }),
  });
}

// The permissions a role carries now (uids).
export function useRolePermissions(roleUid: string | null) {
  return useQuery({
    queryKey: ROLE_ADMIN_KEYS.rolePermissions(roleUid ?? ""),
    enabled: roleUid !== null,
    queryFn: () =>
      getPage(
        `${API_PATHS.adminAccessRoles}/${encodeURIComponent(roleUid ?? "")}/permissions`,
        AdminRolePermissionListSchema,
      ),
  });
}

// Saves the role's permissions: the role carries exactly this list afterwards.
export function useSaveRolePermissions() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      roleUid,
      permissionUids,
      reason,
    }: {
      roleUid: string;
      permissionUids: string[];
      reason: string;
    }) => {
      const response = await fetch(
        `${API_PATHS.adminAccessRoles}/${encodeURIComponent(roleUid)}/permissions`,
        {
          method: "PUT",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ permission_uids: permissionUids, reason }),
        },
      );
      if (!response.ok) throw await failure(response);
    },
    onSettled: (_data, _error, { roleUid }) =>
      queryClient.invalidateQueries({ queryKey: ROLE_ADMIN_KEYS.rolePermissions(roleUid) }),
  });
}
