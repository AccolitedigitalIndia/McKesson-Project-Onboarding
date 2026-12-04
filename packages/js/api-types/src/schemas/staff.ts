import { z } from "zod";

// Staff app access (bff-internal GET /api/access; apps/bff-internal/src/app/main.py).
// Kept in TypeScript only: bff-internal answers with a plain dict today.

export const StaffAccessStatusEnum = z.enum(["granted", "no_app_access", "role_pending"]);
export type StaffAccessStatus = z.infer<typeof StaffAccessStatusEnum>;

export const StaffAccessSchema = z.object({
  // Unknown values fail closed to "no access".
  status: StaffAccessStatusEnum.catch("no_app_access"),
  roles: z.array(z.string()).catch([]),
  name: z.string().catch(""),
  email: z.string().catch(""),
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
