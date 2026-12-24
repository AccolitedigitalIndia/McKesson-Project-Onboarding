// The case page's state lives in the URL (/internal/cases/<id>?tab=…), so a link opens the same
// section and survives a reload. The address names no role.

export const CASE_TABS = ["overview", "tasks"] as const;
export type CaseTab = (typeof CASE_TABS)[number];

export interface CaseSearch {
  /** The section on screen. Absent: the Overview. */
  tab?: CaseTab;
}

export function parseCaseSearch(raw: Record<string, unknown>): CaseSearch {
  const out: CaseSearch = {};
  const tab = CASE_TABS.find((t) => t === raw.tab);
  if (tab && tab !== "overview") out.tab = tab;
  return out;
}
