/** The people the playback page names for a task (its ROLES list), by the role code a task carries. */
const ROLE_NAMES: Record<string, string> = {
  "bd.sales_ae": "Sales (salesperson)",
  "sales.account_manager": "Sales (salesperson)",
  "onboarding.team_lead": "Onboarding Team Lead",
  "onboarding.specialist": "Onboarding Specialist",
  primary: "Primary user (customer)",
  "external.primary": "Primary user (customer)",
  "external.licensing_compliance": "Customer team member (persona role)",
  "external.accounts_payable": "Customer team member (persona role)",
  "external.business_operations": "Customer team member (persona role)",
  "external.credit_signatory": "Signer (customer)",
  "external.gpo_signatory": "Signer (customer)",
  "credit.specialist": "Credit",
  "mdm.specialist": "MDM Specialist",
  "gpo.specialist": "GPO Specialist",
  "technology.specialist": "Technology Specialist",
  "customer_success.specialist": "Customer Success Specialist",
};

/** "Onboarding Team Lead (onboarding.team_lead)": the page's name for the role, then the code the task holds. */
export function roleLabel(role: string | null | undefined): string {
  if (!role) return "none";
  const name = ROLE_NAMES[role];
  return name ? `${name} (${role})` : role;
}

const TEAM_MEMBER_ROLES = new Set([
  "external.licensing_compliance",
  "external.accounts_payable",
  "external.business_operations",
]);

/** The line under a role box on the page: a team's task goes to a member of the team, assigned automatically. */
export function roleBoxNote(role: string | null | undefined): string | null {
  return role && TEAM_MEMBER_ROLES.has(role)
    ? "a member of the team, assigned automatically"
    : null;
}
