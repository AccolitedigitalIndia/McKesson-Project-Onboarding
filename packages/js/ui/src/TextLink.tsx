// Author: Mehzabeen Malik
//
// Figma "Client-McKesson.com-Design-System-2026", Links page, component set
// "Link" (7280:461): Type = Primary | Secondary,
// State = Default | Hover & Active | Focus | Disabled, Icon = None | Left | Right.
//
//   <TextLink>    a TanStack Router link (`to`)
//   <TextAnchor>  a plain <a href> (external URLs, mailto:, tel:)
//
// Every value comes from the --link-* tokens in @lasso/design-tokens.

import { createLink } from "@tanstack/react-router";
import type { ComponentPropsWithRef, MouseEvent, ReactNode } from "react";
import { Chevron, type ChevronDirection } from "./Chevron";
import { cx } from "./cx";

/** Primary: 16/24 (Shared Styles/L). Secondary: 14/24 (Shared Styles/M). Both Medium. */
export type TextLinkVariant = "primary" | "secondary";

const BASE = cx(
  "inline-flex cursor-pointer items-center gap-(--link-gap) font-medium text-(--link-fg) no-underline",
  "rounded-(--link-focus-radius)",
  "not-data-disabled:hover:underline not-data-disabled:active:underline",
  "focus-visible:outline-(length:--focus-ring-width) focus-visible:outline-offset-(--focus-ring-offset) focus-visible:outline-(--link-focus-ring)",
  "data-disabled:cursor-not-allowed data-disabled:text-(--link-fg-disabled)",
);

const VARIANTS: Record<TextLinkVariant, string> = {
  primary: "type-body-l",
  secondary: "type-body-m",
};

/** The classes for a link of the given variant, for the rare element neither component fits. */
export function textLinkClassName({
  variant = "primary",
  className,
}: { variant?: TextLinkVariant; className?: string } = {}): string {
  return cx(BASE, VARIANTS[variant], className);
}

export type TextAnchorProps = Omit<ComponentPropsWithRef<"a">, "children"> & {
  /** Figma "Type". Defaults to primary. */
  variant?: TextLinkVariant;
  /** Figma "Icon": a chevron before (left) or after (right) the text. */
  chevron?: ChevronDirection;
  /** Renders without an href and ignores clicks; announced as a disabled link. */
  disabled?: boolean;
  children: ReactNode;
};

function preventDefault(event: MouseEvent) {
  event.preventDefault();
}

export function TextAnchor({
  variant = "primary",
  chevron,
  disabled,
  href,
  onClick,
  className,
  children,
  ...rest
}: TextAnchorProps) {
  return (
    <a
      {...rest}
      href={disabled ? undefined : href}
      onClick={disabled ? preventDefault : onClick}
      role={disabled ? "link" : rest.role}
      aria-disabled={disabled || undefined}
      data-variant={variant}
      data-disabled={disabled ? "" : undefined}
      className={textLinkClassName({ variant, className })}
    >
      {chevron === "left" && (
        <Chevron direction="left" className="size-(--link-icon-size) shrink-0" />
      )}
      {children}
      {chevron === "right" && (
        <Chevron direction="right" className="size-(--link-icon-size) shrink-0" />
      )}
    </a>
  );
}

/** A TanStack Router link in the design-system style: `<TextLink to="/help">`. */
export const TextLink = createLink(TextAnchor);
