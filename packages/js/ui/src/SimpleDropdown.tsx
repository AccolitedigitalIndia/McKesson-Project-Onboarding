// Author: Mehzabeen Malik
//
// SimpleDropdown: the design system's Dropdown (7509:1846), the Link Blue label with a 16px down
// arrow that heads a table column and opens a choice (here: sort). S Medium 12/16, 4px between the
// label and the arrow; a Blue · 5 background with 8px padding and corners on hover, a 1px Navy
// outline on keyboard focus. The padding sits in a negative margin, so hover does not move it.

import type { ComponentPropsWithRef, ReactNode } from "react";
import { cx } from "./cx";
import { ChevronDownGlyph } from "./glyphs";

export interface SimpleDropdownProps extends Omit<ComponentPropsWithRef<"button">, "children"> {
  children: ReactNode;
  /** Turns the arrow up (e.g. sorted ascending, or the choice list is open). */
  flipped?: boolean;
}

export function SimpleDropdown({
  children,
  flipped = false,
  className,
  type = "button",
  ...rest
}: SimpleDropdownProps) {
  return (
    <button
      type={type}
      className={cx(
        "text-(--dropdown-fg) rounded-(--control-hover-radius) -m-2 inline-flex cursor-pointer items-center gap-1 p-2 text-xs font-medium leading-4",
        "hover:bg-(--control-hover-bg) focus-visible:outline-(--control-focus-ring) focus-visible:outline-1 focus-visible:outline-offset-0",
        className,
      )}
      {...rest}
    >
      {children}
      <ChevronDownGlyph className={cx("transition-transform", flipped && "rotate-180")} />
    </button>
  );
}
