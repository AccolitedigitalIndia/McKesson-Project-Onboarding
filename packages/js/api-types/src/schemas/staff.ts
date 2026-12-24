import { z } from "zod";

// Staff app access (bff-internal GET /api/access; apps/mckesson-onboard-bff-internal/src/app/main.py).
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
  // The role whose dashboard the person works in (the one they chose, else their highest-priority
  // role); null for someone with no dashboard role. Display and routing only: the server decides
  // what any call may see.
  current_role: z.string().nullable().catch(null),
});
export type StaffAccess = z.infer<typeof StaffAccessSchema>;

// Handoff readiness of an onboarding (bff-internal GET /workflow/onboardings/:id/milestones, from
// the workflow runner): the milestones each function needs, and which are reached. The worker
// works the status out from the case's facts; nothing here decides it.
export const FunctionStatusEnum = z.enum(["not_started", "in_progress", "complete"]);
export type FunctionStatus = z.infer<typeof FunctionStatusEnum>;

export const HandoffMilestoneSchema = z.object({
  key: z.string(),
  label: z.string(),
  done: z.boolean(),
  // The first milestone of its function that is not done.
  next: z.boolean(),
});
export type HandoffMilestone = z.infer<typeof HandoffMilestoneSchema>;

export const HandoffFunctionSchema = z.object({
  key: z.string(),
  label: z.string(),
  status: FunctionStatusEnum,
  done_count: z.number().int(),
  total: z.number().int(),
  milestones: z.array(HandoffMilestoneSchema),
});
export type HandoffFunction = z.infer<typeof HandoffFunctionSchema>;

export const HandoffReadinessSchema = z.object({
  onboarding_id: z.string(),
  functions: z.array(HandoffFunctionSchema),
});
export type HandoffReadiness = z.infer<typeof HandoffReadinessSchema>;

// Role labels the web app checks for (bff-internal adds "admin" for staff who may manage roles).
export const STAFF_ROLES = {
  admin: "admin",
  specialist: "specialist",
  // Created in dev and QA only (migration WFRUNNER_0001); may use the Workflow Test Console.
  wfRunner: "system.wf_runner",
} as const;

// McKesson staff roles with a Command Center dashboard, plus the portal administrator. The value
// is the role's name in the portal's own tables (onboard.auth_group.group_name, seeded by the
// permission matrix: migrations 0011 and CCD_0001); an administrator assigns them, and GET /api/access
// lists the ones a staff member holds in `roles`. Mirrors StaffRole in onboard-schemas
// (shared_api/schemas.py). Show STAFF_ROLE_LABELS to people, never the key.
// Listed in STAFF_ROLE_ORDER: the first one a person holds is the dashboard they land on.
export const StaffRoleEnum = z.enum([
  "onboarding.team_lead",
  "onboarding.specialist",
  "bd.sales_ae",
  "credit.specialist",
  "gpo.specialist",
  "mdm.specialist",
  "portal.admin",
]);
export type StaffRole = z.infer<typeof StaffRoleEnum>;

export const STAFF_ROLE_ORDER: readonly StaffRole[] = StaffRoleEnum.options;

export const STAFF_ROLE_LABELS: Record<StaffRole, string> = {
  "onboarding.specialist": "Onboarding Specialist",
  "onboarding.team_lead": "Onboarding Team Lead",
  "bd.sales_ae": "Sales / Account Manager",
  "credit.specialist": "Credit / Underwriting Specialist",
  "gpo.specialist": "GPO Specialist",
  "mdm.specialist": "MDM Specialist",
  "portal.admin": "Portal administrator",
};

/** The staff roles this app knows among `roles` (an access answer's list), in STAFF_ROLE_ORDER.
 * Anything else in the list (a role added later, the "admin" label) is left out. */
export function staffRolesIn(roles: readonly string[]): StaffRole[] {
  return STAFF_ROLE_ORDER.filter((role) => roles.includes(role));
}

// GET /api/admin/settings (placeholder until Admin settings is designed).
export const AdminSettingsSchema = z.object({ note: z.string().optional() });
export type AdminSettings = z.infer<typeof AdminSettingsSchema>;

// The Workflow Test Console (Admin section): for staff who may manage roles ("admin") or hold the
// wf_runner role (created in dev and QA only). Display only: bff-internal checks the permission.
export const WF_CONSOLE_ROLES = [STAFF_ROLES.admin, STAFF_ROLES.wfRunner] as const;
export function canUseWfConsole(access: StaffAccess): boolean {
  const allowed: readonly string[] = WF_CONSOLE_ROLES;
  return access.status === "granted" && access.roles.some((role) => allowed.includes(role));
}
