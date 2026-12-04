import { z } from "zod";

// Staff app access (bff-internal GET /api/access; apps/bff-internal/src/app/staff_access.py).
// Mirrors StaffRole / StaffAccessResponse in onboard-schemas (shared_api/schemas.py).

export const StaffAccessStatusEnum = z.enum(["granted", "no_app_access", "role_pending"]);
export type StaffAccessStatus = z.infer<typeof StaffAccessStatusEnum>;

// McKesson staff roles. The value is the stable key: STAFF_ROLE_GROUPS maps Okta groups to it,
// and it is the portal role name (onboard.auth_group). Show STAFF_ROLE_LABELS to people.
// Listed in STAFF_ROLE_ORDER: the first role a user holds is their primaryRole.
export const StaffRoleEnum = z.enum([
  "onboarding_specialist",
  "onboarding_team_lead",
  "sales_account_manager",
  "credit_underwriting",
  "gpo_specialist",
  "mdm_specialist",
  "admin",
]);
export type StaffRole = z.infer<typeof StaffRoleEnum>;

export const STAFF_ROLES = StaffRoleEnum.enum;

export const STAFF_ROLE_ORDER: readonly StaffRole[] = StaffRoleEnum.options;

export const STAFF_ROLE_LABELS: Record<StaffRole, string> = {
  onboarding_specialist: "Onboarding Specialist",
  onboarding_team_lead: "Onboarding Team Lead",
  sales_account_manager: "Sales / Account Manager",
  credit_underwriting: "Credit / Underwriting",
  gpo_specialist: "GPO Specialist",
  mdm_specialist: "MDM Specialist",
  admin: "Administrator",
};

export const StaffAccessSchema = z.object({
  // Unknown values fail closed to "no access".
  status: StaffAccessStatusEnum.catch("no_app_access"),
  // A role this app does not know (a newer server) is dropped, not fatal.
  roles: z
    .array(z.string())
    .catch([])
    .transform((roles) => roles.filter((r): r is StaffRole => StaffRoleEnum.safeParse(r).success)),
  // Which per-role dashboard the user lands on; null until a role is granted.
  primaryRole: StaffRoleEnum.nullable().catch(null),
  name: z.string().catch(""),
  email: z.string().catch(""),
});
export type StaffAccess = z.infer<typeof StaffAccessSchema>;
// Same shape under the Pydantic model's name (StaffAccessResponse), for the contract drift check.
export const StaffAccessResponseSchema = StaffAccessSchema;

// GET /api/admin/settings (placeholder until Admin settings is designed).
export const AdminSettingsSchema = z.object({ note: z.string().optional() });
export type AdminSettings = z.infer<typeof AdminSettingsSchema>;
