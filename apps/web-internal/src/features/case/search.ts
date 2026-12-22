// The case page's state lives in the URL (/internal/cases/<id>?role=…&tab=…), so a link opens
// the same section in the same role and survives a reload.

export const CASE_TABS = ["overview", "tasks"] as const;
export type CaseTab = (typeof CASE_TABS)[number];

export interface CaseSearch {
  /** The role the case is opened in, as in the dashboard's address ("onboarding-specialist"). */
  role?: string;
  /** The section on screen. Absent: the Overview. */
  tab?: CaseTab;
}

const ROLE_SLUG = /^[a-z]+(-[a-z]+)*$/;

export function parseCaseSearch(raw: Record<string, unknown>): CaseSearch {
  const out: CaseSearch = {};
  if (typeof raw.role === "string" && raw.role.length <= 64 && ROLE_SLUG.test(raw.role))
    out.role = raw.role;
  const tab = CASE_TABS.find((t) => t === raw.tab);
  if (tab && tab !== "overview") out.tab = tab;
  return out;
}
