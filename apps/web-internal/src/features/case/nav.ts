import type { CaseDetailResponse } from "@mckesson/api-types";
import { NAV } from "../../content/caseCopy";
import type { CaseTab } from "./search";

// The case page's left rail: the Overview and the Tasks, for every role. (The other sections of
// the Case Details prototype, `navFor`, are not built yet.)

export interface CaseNavItem {
  tab: CaseTab;
  label: string;
  count?: number;
  urgent?: boolean;
}

export interface CaseNavGroup {
  label: string;
  items: CaseNavItem[];
}

export function caseNav(detail: CaseDetailResponse): CaseNavGroup[] {
  const onboarding = detail.role.startsWith("onboarding.");
  const overview: CaseNavItem = {
    tab: "overview",
    label: NAV.overview,
    count: onboarding ? detail.attention.length : undefined,
    urgent: detail.attention.some((a) => a.kind === "overdue_issue"),
  };
  // Tasks, with their open count (the server counts what this role sees). Sales has no Tasks
  // page in the prototype; the workflow engine gives Sales tasks of its own (step 1: the review,
  // missing mandatory data), so it has one here.
  const tasks: CaseNavItem = {
    tab: "tasks",
    label: NAV.tasks,
    count: detail.openTasks ?? undefined,
  };
  return [{ label: NAV.caseGroup, items: [overview, tasks] }];
}

/** The section on screen: the one the address names if this role has it, else the Overview. */
export function currentItem(groups: CaseNavGroup[], tab: CaseTab | undefined): CaseNavItem {
  const items = groups.flatMap((g) => g.items);
  return items.find((i) => i.tab === (tab ?? "overview")) ?? items[0]!;
}
