// Author: Mehzabeen Malik
//
// The 16px chevron of the design system's Buttons and Links (Figma components
// "16/right arrow" 7272:8472 and "16/left arrow" 7272:8471): a rounded 6×11
// glyph sitting slightly below the centre of its 16px box, so it lines up
// with the link text. Up and down turn the right-hand glyph.
// Decorative: the control's text carries the meaning.
//
// This is not the Iconography page's 16/arrow-* set (wider, 7×12.7): Buttons
// and Links use their own glyph, so Chevron draws that one.

import { cx } from "./cx";

/** Where a Button's or Link's chevron sits: before (left) or after (right) the text. */
export type ChevronDirection = "left" | "right";

const RIGHT =
  "M5.94367 3C5.71684 3 5.48529 3.07789 5.30572 3.23826C4.92295 3.58191 4.89459 4.15925 5.24901 4.53497L8.99164 8.49841L5.24901 12.4618C4.89459 12.833 4.92295 13.4149 5.30572 13.7586C5.69321 14.1022 6.28863 14.0747 6.64305 13.7036L10.57 9.54311C10.8346 9.28651 11 8.90621 11 8.50299C11 8.09977 10.8393 7.71947 10.5416 7.43538L6.64305 3.30241C6.45402 3.1008 6.19884 3 5.94367 3Z";

const LEFT =
  "M10.0563 3C10.2832 3 10.5147 3.07789 10.6943 3.23826C11.0771 3.58191 11.1054 4.15925 10.751 4.53497L7.00836 8.49841L10.751 12.4618C11.1054 12.833 11.0771 13.4149 10.6943 13.7586C10.3068 14.1022 9.71137 14.0747 9.35695 13.7036L5.43002 9.54311C5.16539 9.28651 5 8.90621 5 8.50299C5 8.09977 5.16067 7.71947 5.45838 7.43538L9.35695 3.30241C9.54598 3.1008 9.80116 3 10.0563 3Z";

export function Chevron({
  direction,
  className,
}: {
  direction: ChevronDirection | "up" | "down";
  className?: string;
}) {
  return (
    <svg
      viewBox="0 0 16 16"
      width={16}
      height={16}
      fill="currentColor"
      aria-hidden="true"
      focusable="false"
      data-chevron={direction}
      className={cx(
        direction === "up" && "-rotate-90",
        direction === "down" && "rotate-90",
        className,
      )}
    >
      <path d={direction === "left" ? LEFT : RIGHT} />
    </svg>
  );
}
