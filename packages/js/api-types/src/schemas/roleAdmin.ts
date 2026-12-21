import { z } from "zod";

// Role administration for staff (bff-internal /api/admin/access/*, a pass-through to the
// user-service, administrators only). Only the fields the Admin page reads are listed; the service
// sends more and zod drops what is not named.

// A role (onboard.auth_group). `group_name` is the role code, for example "onboarding.specialist".
export const AdminRoleSchema = z.object({
  uid: z.string(),
  group_name: z.string(),
  role_type: z.enum(["internal", "external"]),
  description: z.string().nullable(),
  is_active: z.boolean(),
});
export type AdminRole = z.infer<typeof AdminRoleSchema>;

export const AdminRolePageSchema = z.object({
  items: z.array(AdminRoleSchema),
  total: z.number().int(),
});
export type AdminRolePage = z.infer<typeof AdminRolePageSchema>;

// A permission (onboard.auth_permission). `code` is fixed once created: the portal checks it by name.
export const AdminPermissionSchema = z.object({
  uid: z.string(),
  code: z.string(),
  description: z.string().nullable(),
  is_active: z.boolean(),
});
export type AdminPermission = z.infer<typeof AdminPermissionSchema>;

export const AdminPermissionPageSchema = z.object({
  items: z.array(AdminPermissionSchema),
  total: z.number().int(),
});
export type AdminPermissionPage = z.infer<typeof AdminPermissionPageSchema>;

// The permissions one role carries (onboard.auth_group_permission), as permission uids.
export const AdminRolePermissionListSchema = z.object({
  items: z.array(z.object({ uid: z.string(), group_uid: z.string(), permission_uid: z.string() })),
});
export type AdminRolePermissionList = z.infer<typeof AdminRolePermissionListSchema>;

// A staff member (an internal user), as the picker lists them.
export const AdminStaffUserSchema = z.object({
  uid: z.string(),
  email: z.string(),
  display_name: z.string(),
  status: z.string(),
});
export type AdminStaffUser = z.infer<typeof AdminStaffUserSchema>;

export const AdminStaffPageSchema = z.object({
  items: z.array(AdminStaffUserSchema),
  total: z.number().int(),
});
export type AdminStaffPage = z.infer<typeof AdminStaffPageSchema>;

// One role held by one staff member in one tenant (onboard.user_group).
export const AdminRoleAssignmentSchema = z.object({
  uid: z.string(),
  user_uid: z.string(),
  group_uid: z.string(),
  tenant_uid: z.string(),
});
export type AdminRoleAssignment = z.infer<typeof AdminRoleAssignmentSchema>;

export const AdminRoleAssignmentPageSchema = z.object({
  items: z.array(AdminRoleAssignmentSchema),
  total: z.number().int(),
});
export type AdminRoleAssignmentPage = z.infer<typeof AdminRoleAssignmentPageSchema>;

// The user-service's error body. The page maps `code` to its own sentence and never shows `message`.
export const AdminAccessErrorSchema = z.object({ code: z.string() });
export type AdminAccessError = z.infer<typeof AdminAccessErrorSchema>;
