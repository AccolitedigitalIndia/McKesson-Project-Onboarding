import { z } from "zod";

// Staff app access (bff-internal GET /api/access; apps/bff-internal/src/app/main.py).
// Kept in TypeScript only: bff-internal answers with a plain dict today.

export const StaffAccessStatusEnum = z.enum(["granted", "no_app_access", "role_pending"]);
export type StaffAccessStatus = z.infer<typeof StaffAccessStatusEnum>;

// An internal tenant the staff member belongs to (for example Provider Solutions, code "PS").
export const TenantRefSchema = z.object({ code: z.string(), name: z.string() });
export type TenantRef = z.infer<typeof TenantRefSchema>;

export const StaffAccessSchema = z.object({
  // Unknown values fail closed to "no access".
  status: StaffAccessStatusEnum.catch("no_app_access"),
  roles: z.array(z.string()).catch([]),
  name: z.string().catch(""),
  email: z.string().catch(""),
  // Fail closed: no tenants, and not a member of the super tenant. Display only: a malformed value
  // shows as "no tenants" and must never decide access; the services enforce visibility.
  tenants: z.array(TenantRefSchema).catch([]),
  is_super: z.boolean().catch(false),
});
export type StaffAccess = z.infer<typeof StaffAccessSchema>;

// Role labels the web app checks for (bff-internal adds "admin" for staff who may manage roles).
export const STAFF_ROLES = {
  admin: "admin",
  specialist: "specialist",
} as const;

// GET /api/admin/settings (placeholder until Admin settings is designed).
export const AdminSettingsSchema = z.object({ note: z.string().optional() });
export type AdminSettings = z.infer<typeof AdminSettingsSchema>;
