// Author: Mehzabeen Malik
//
// Figma "Client-McKesson.com-Design-System-2026", Links page, component set
// "Link" (7280:461): Type = Primary | Secondary,
// State = Default | Hover & Active | Focus | Disabled, Icon = None | Left | Right.
//
//   <TextLink>    a TanStack Router link (`to`)
//   <TextAnchor>  a plain <a href> (external URLs, mailto:, tel:)
//
// Every value comes from the --link-* tokens in @mckesson/design-tokens.
//
// Additions for the sign-in designs (Figma "CR - UI Sign In - Create Account"):
//   variant="inline"  a link inside a sentence: the surrounding text style,
//                     always underlined ("contact IT Support", legal line)
//   underline         always underlined (the footer links)
//   External https:/http:/mailto: links open in a new tab and tell screen
//   readers so. A TextAnchor without an href (a URL not configured yet)
//   renders its text as plain text instead of a dead link.

import { createLink } from "@tanstack/react-router";
import type { ComponentPropsWithRef, MouseEvent, ReactNode } from "react";
import { Chevron, type ChevronDirection } from "./Chevron";
import { cx } from "./cx";

/**
 * Primary: 14/24 (Shared Styles/M). Secondary: 12/16 (Shared Styles/S). Both Medium; hover looks
 * like the resting link (DS Links page, 7280:503).
 * Inline: inside a sentence, inherits its size, always underlined; Semibold on hover (7422:3294).
 */
export type TextLinkVariant = "primary" | "secondary" | "inline";

const BASE = cx(
  "cursor-pointer text-(--link-fg) no-underline",
  "rounded-(--link-focus-radius)",
  "focus-visible:outline-(length:--focus-ring-width) focus-visible:outline-offset-(--focus-ring-offset) focus-visible:outline-(--link-focus-ring)",
  "data-disabled:cursor-not-allowed data-disabled:text-(--link-fg-disabled)",
);

const STANDALONE = "inline-flex items-center gap-(--link-gap) font-medium";

const VARIANTS: Record<TextLinkVariant, string> = {
  primary: cx(STANDALONE, "text-(length:--link-primary-font-size)/(--link-primary-line-height)"),
  secondary: cx(
    STANDALONE,
    "text-(length:--link-secondary-font-size)/(--link-secondary-line-height)",
  ),
  inline: "underline not-data-disabled:hover:font-semibold not-data-disabled:active:font-semibold",
};

/** The classes for a link of the given variant, for the rare element neither component fits. */
export function textLinkClassName({
  variant = "primary",
  underline = false,
  className,
}: { variant?: TextLinkVariant; underline?: boolean; className?: string } = {}): string {
  return cx(BASE, VARIANTS[variant], underline && "underline", className);
}

const EXTERNAL = /^(https?:|mailto:)/i;

/** Screen-reader text after a link that opens in a new tab. */
export const NEW_TAB_LABEL = "(opens in a new tab)";

export type TextAnchorProps = Omit<ComponentPropsWithRef<"a">, "children"> & {
  /** Figma "Type". Defaults to primary. */
  variant?: TextLinkVariant;
  /** Figma "Icon": a chevron before (left) or after (right) the text. */
  chevron?: ChevronDirection;
  /** Renders without an href and ignores clicks; announced as a disabled link. */
  disabled?: boolean;
  /** Always underlined (standalone links are not underlined, even on hover). */
  underline?: boolean;
  /** Open in a new tab. Defaults to true for https:, http: and mailto: links. */
  newTab?: boolean;
  /** Screen-reader text for links that open in a new tab. */
  newTabLabel?: string;
  children: ReactNode;
};

function preventDefault(event: MouseEvent) {
  event.preventDefault();
}

export function TextAnchor({
  variant = "primary",
  chevron,
  disabled,
  underline,
  newTab,
  newTabLabel = NEW_TAB_LABEL,
  href,
  onClick,
  className,
  children,
  ...rest
}: TextAnchorProps) {
  if (!href && !disabled && !rest.role) {
    // Not configured yet: show the words, not a dead link.
    return <span className={className}>{children}</span>;
  }
  const opensNewTab = !disabled && (newTab ?? (href ? EXTERNAL.test(href) : false));
  return (
    <a
      {...rest}
      href={disabled ? undefined : href}
      onClick={disabled ? preventDefault : onClick}
      role={disabled ? "link" : rest.role}
      aria-disabled={disabled || undefined}
      {...(opensNewTab ? { target: "_blank", rel: "noopener noreferrer" } : {})}
      data-variant={variant}
      data-disabled={disabled ? "" : undefined}
      className={textLinkClassName({ variant, underline, className })}
    >
      {chevron === "left" && (
        <Chevron direction="left" className="size-(--link-icon-size) shrink-0" />
      )}
      {children}
      {opensNewTab && <span className="sr-only"> {newTabLabel}</span>}
      {chevron === "right" && (
        <Chevron direction="right" className="size-(--link-icon-size) shrink-0" />
      )}
    </a>
  );
}

/** A TanStack Router link in the design-system style: `<TextLink to="/help">`. */
export const TextLink = createLink(TextAnchor);
