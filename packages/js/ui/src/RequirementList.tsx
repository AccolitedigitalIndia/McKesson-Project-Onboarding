// Author: Mehzabeen Malik
//
// A checklist the user works through as they type, e.g. "Password must
// include" on 2.8 / 3.8 (Figma "UI - Sign In and Create Account", 2526:3253).
// Figma draws each rule as a 4px Navy · 100 bullet before M Regular Navy · 80
// text. A rule that is met swaps its bullet for a teal check (not in Figma);
// both sit in the same 16px slot, so the text never moves as rules flip.

import type { ReactNode } from "react";
import { CheckIcon } from "./icons";

export interface Requirement {
  /** A stable key, e.g. "min_length". */
  id: string;
  label: ReactNode;
  met: boolean;
}

export interface RequirementListProps {
  id?: string;
  /** "Password must include". */
  title: string;
  items: Requirement[];
  /** Screen-reader words after each item: met / not met. */
  metLabel: string;
  notMetLabel: string;
}

export function RequirementList({ id, title, items, metLabel, notMetLabel }: RequirementListProps) {
  return (
    <div id={id} className="flex flex-col gap-2">
      <p className="type-body-m text-(--requirement-title) font-medium">{title}</p>
      <ul className="flex flex-col gap-0.5">
        {items.map((item) => (
          <li
            key={item.id}
            data-met={item.met ? "" : undefined}
            className="type-body-m text-(--requirement-fg) flex items-center gap-1"
          >
            <span aria-hidden="true" className="flex size-4 shrink-0 items-center justify-center">
              {item.met ? (
                <CheckIcon size={16} className="text-(--requirement-met)" />
              ) : (
                <span className="bg-(--requirement-bullet) size-1 rounded-full" />
              )}
            </span>
            <span>
              {item.label}
              <span className="sr-only">
                {", "}
                {item.met ? metLabel : notMetLabel}
              </span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
