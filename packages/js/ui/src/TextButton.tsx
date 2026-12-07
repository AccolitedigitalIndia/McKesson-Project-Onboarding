// Author: Mehzabeen Malik
//
// A <button> that looks like a secondary Link (14/24 medium, Link Blue), for
// actions rather than navigation: "Use a different email", "Resend".

import type { ButtonHTMLAttributes } from "react";
import { Chevron, type ChevronDirection } from "./Chevron";
import { cx } from "./cx";
import { textLinkClassName } from "./TextLink";

export interface TextButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** A chevron after the text, as in Figma Link Icon=Right ("Resend"). */
  chevron?: ChevronDirection;
}

export function TextButton({ chevron, className, children, ...props }: TextButtonProps) {
  const disabled =
    props.disabled || props["aria-disabled"] === true || props["aria-disabled"] === "true";
  return (
    <button
      type="button"
      {...props}
      data-disabled={disabled ? "" : undefined}
      className={textLinkClassName({
        variant: "secondary",
        className: cx("bg-transparent", className),
      })}
    >
      {chevron === "left" && (
        <Chevron direction="left" className="size-(--link-icon-size) shrink-0" />
      )}
      {children}
      {chevron === "right" && (
        <Chevron direction="right" className="size-(--link-icon-size) shrink-0" />
      )}
    </button>
  );
}
