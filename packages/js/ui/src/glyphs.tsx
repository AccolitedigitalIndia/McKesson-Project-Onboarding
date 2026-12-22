// Author: Mehzabeen Malik
//
// Glyphs from Figma "UI – Dashboard", exactly as exported (@mckesson/design-tokens/icons), drawn
// through a CSS mask in the current text colour. The shape is Figma's; the colour follows the
// component (white on the hero, Link Blue on white, white on hover). Same props as the Material
// icons in icons.tsx, so either fits an `icon` prop. Hidden from assistive tech: the text next to
// a glyph, or the control's name, carries the meaning.

import arrowForward from "@mckesson/design-tokens/icons/arrow-forward.svg";
import arrowRight from "@mckesson/design-tokens/icons/arrow-right.svg";
import check from "@mckesson/design-tokens/icons/check.svg";
import chevronDown from "@mckesson/design-tokens/icons/chevron-down.svg";
import close from "@mckesson/design-tokens/icons/close.svg";
import edit from "@mckesson/design-tokens/icons/edit.svg";
import dataTable from "@mckesson/design-tokens/icons/data-table.svg";
import draft from "@mckesson/design-tokens/icons/draft.svg";
import eventNote from "@mckesson/design-tokens/icons/event-note.svg";
import filter from "@mckesson/design-tokens/icons/filter.svg";
import homeStorage from "@mckesson/design-tokens/icons/home-storage.svg";
import info from "@mckesson/design-tokens/icons/info.svg";
import listAlt from "@mckesson/design-tokens/icons/list-alt.svg";
import search from "@mckesson/design-tokens/icons/search.svg";
import type { CSSProperties } from "react";
import { cx } from "./cx";
import type { IconProps } from "./icons";

function maskGlyph(name: string, src: string, width: number, height = width) {
  function Glyph({ size, className, style }: IconProps) {
    const w = size ?? width;
    const h = size ?? height;
    const mask: CSSProperties = {
      width: w,
      height: h,
      maskImage: `url("${src}")`,
      WebkitMaskImage: `url("${src}")`,
      maskSize: "contain",
      WebkitMaskSize: "contain",
      maskRepeat: "no-repeat",
      WebkitMaskRepeat: "no-repeat",
      maskPosition: "center",
      WebkitMaskPosition: "center",
      ...style,
    };
    return (
      <span
        aria-hidden="true"
        data-glyph={name}
        style={mask}
        className={cx("inline-block shrink-0 bg-current", className)}
      />
    );
  }
  Glyph.displayName = `${name}Glyph`;
  return Glyph;
}

/** 16/arrow forward (12px): open a case, apply a hero filter. */
export const ArrowForwardGlyph = maskGlyph("ArrowForward", arrowForward, 12);
/** 16/right arrow: after a link, "View Accounts". */
export const ArrowRightGlyph = maskGlyph("ArrowRight", arrowRight, 16);
/** 16/down arrow: table sort, row expand, filter section toggle. */
export const ChevronDownGlyph = maskGlyph("ChevronDown", chevronDown, 16);
/** 16/info (12px): next to a title that has a note. */
export const InfoGlyph = maskGlyph("Info", info, 12);
/** 16/search. */
export const SearchGlyph = maskGlyph("Search", search, 16);
/** 16/filter: "Filter By". */
/** "edit" (a pen over a square): the change-in-place mark beside a link ("Assign", the owner). */
export const EditGlyph = maskGlyph("Edit", edit, 12);

export const FilterGlyph = maskGlyph("Filter", filter, 16);
/** Close (16px): drawers and panels. */
export const CloseGlyph = maskGlyph("Close", close, 16);
/** The checkbox tick (14×10). */
export const CheckGlyph = maskGlyph("Check", check, 14, 10);

// The left rail's links (Figma "UI – case details" 200:36521), 16px each.
/** home_storage: Overview. */
export const HomeStorageGlyph = maskGlyph("HomeStorage", homeStorage, 16);
/** data_table: Data verification. */
export const DataTableGlyph = maskGlyph("DataTable", dataTable, 16);
/** draft: Documents. */
export const DraftGlyph = maskGlyph("Draft", draft, 16);
/** list_alt: Tasks. */
export const ListAltGlyph = maskGlyph("ListAlt", listAlt, 16);
/** event_note: Activity. */
export const EventNoteGlyph = maskGlyph("EventNote", eventNote, 16);
