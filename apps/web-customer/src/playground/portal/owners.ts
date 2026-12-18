// Who owns what. Every page of the wizard belongs to a section, and every section has one owner:
// the primary contact unless they handed it to someone. One place answers "who handled this?".

import { PAGE_BY_ID } from "../data/journey";
import { PRACTICE, PREP_SECTIONS, type PrepSection } from "../data/sections";
import { effectiveDoc, type CoreState } from "../derive";
import type { Contact, CustomerStatus } from "../types";
import { asksFor, docsFor } from "./StepCards";

/** Every section the portal tracks, in the order a customer meets them. */
export { PRACTICE };
export const ALL_SECTIONS: PrepSection[] = [PRACTICE, ...PREP_SECTIONS];

export function scopeOfPage(pageId: string): PrepSection | undefined {
  return ALL_SECTIONS.find((s) => s.pages.includes(pageId));
}

export function initialsOf(name: string): string {
  return name
    .replace(/^Dr\.\s+/, "")
    .split(" ")
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
}

export type SectionState = Extract<CustomerStatus, "Not started" | "In progress" | "Done">;

export function progressOfPages(s: CoreState, pages: string[]) {
  let done = 0;
  let total = 0;
  for (const pid of pages) {
    const page = PAGE_BY_ID[pid];
    if (!page) continue;
    if (page.kind === "asks")
      for (const a of asksFor(page.stepIds, s.answers, page.id)) {
        total++;
        const ans = s.answers[a.id];
        if (!a.required || (ans?.value.trim() && ans.state !== "prefilled")) done++;
      }
    if (page.kind === "docs")
      for (const d of docsFor(page.stepIds, s.answers, page.id)) {
        total++;
        if (effectiveDoc(s, d.id).status === "pending") done++;
      }
  }
  return { done, total };
}

export function stateOf(done: number, total: number): SectionState {
  return total > 0 && done === total ? "Done" : done === 0 ? "Not started" : "In progress";
}

export function ownerOf(
  s: { assignments: Record<string, string>; contacts: Contact[] },
  sectionId: string,
): Contact | undefined {
  return s.contacts.find((c) => c.id === s.assignments[sectionId]);
}

/** Each part of a category can have its own owner. A part follows its category unless it is set. */
export function ownerOfPage(
  s: { assignments: Record<string, string>; contacts: Contact[] },
  pageId: string,
): Contact | undefined {
  const sec = scopeOfPage(pageId);
  const id = s.assignments[pageId] ?? (sec ? s.assignments[sec.id] : undefined);
  return id && id !== "self" ? s.contacts.find((c) => c.id === id) : undefined;
}

/** One line for a whole category: the owner, or every owner when the parts differ. */
export function ownerSummary(
  s: { assignments: Record<string, string>; contacts: Contact[] },
  sec: PrepSection,
  youName: string,
): { name: string; role: string } {
  const owners = sec.pages.map((pid) => ownerOfPage(s, pid));
  const names = [...new Set(owners.map((o) => o?.name ?? youName))];
  if (names.length === 1) {
    const o = owners[0];
    return { name: names[0], role: o ? o.role : "Practice lead" };
  }
  return { name: names.join(", "), role: "Varies by part" };
}

/** How to address someone: "Dr. Patel" for doctors, otherwise the first name. */
export function greetName(name: string): string {
  const parts = name.split(" ");
  return parts[0] === "Dr." ? `Dr. ${parts[parts.length - 1]}` : parts[0];
}
