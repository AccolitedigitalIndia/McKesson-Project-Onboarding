// Author: Mehzabeen Malik
//
// Figma "Client-McKesson.com-Design-System-2026", Buttons page, component set
// "Button" (7132:10526): Type = Primary | Secondary | Tertiary,
// State = Default | Hover & Active | Focus | Disabled, Icon = None | Left | Right.
//
// Three ways to render one:
//   <Button>        a <button>, for actions
//   <ButtonLink>    a router link that looks like a button (TanStack Router `to`)
//   <ButtonAnchor>  a plain <a href> that looks like a button (external URLs)
//
// Every value comes from the --button-* tokens in @mckesson/design-tokens.
//
// Additions for the sign-in designs: `fullWidth` (the buttons span the card),
// aria-disabled="true" gets the disabled look while staying focusable (a form
// that is busy keeps focus on its button), and ButtonAnchor's
// `unavailableHint` for a destination whose URL is not configured yet.

import { createLink } from "@tanstack/react-router";
import {
  useId,
  type ComponentPropsWithRef,
  type ComponentType,
  type MouseEvent,
  type ReactNode,
} from "react";
import { Chevron, type ChevronDirection } from "./Chevron";
import { NEW_TAB_LABEL } from "./TextLink";
import { cx } from "./cx";
import type { IconProps } from "./icons";

export type ButtonVariant = "primary" | "secondary" | "tertiary";

const BASE = cx(
  "inline-flex shrink-0 cursor-pointer items-center justify-center gap-(--button-gap) whitespace-nowrap no-underline select-none",
  "rounded-(--button-radius) type-body-m font-medium transition-colors duration-150",
  "focus-visible:outline-(length:--focus-ring-width) focus-visible:outline-offset-(--focus-ring-offset)",
  "data-disabled:cursor-not-allowed",
);

// Primary and Secondary are 44px high; Tertiary is the 32px button.
const SIZE_MD = "min-h-(--button-md-height) px-(--button-md-padding-x) py-(--button-md-padding-y)";
const SIZE_SM = "min-h-(--button-sm-height) px-(--button-sm-padding-x) py-(--button-sm-padding-y)";

// Primary and Tertiary share colors. Hover and active are the same state in Figma.
const PRIMARY_COLORS = cx(
  "bg-(--button-primary-bg) text-(--button-primary-fg)",
  "not-data-disabled:hover:bg-(--button-primary-bg-hover) not-data-disabled:hover:text-(--button-primary-fg-hover)",
  "not-data-disabled:active:bg-(--button-primary-bg-hover) not-data-disabled:active:text-(--button-primary-fg-hover)",
  // Hover and active draw a 1px white line inside the navy fill on every type (DS 7277:9952).
  "not-data-disabled:hover:inset-ring not-data-disabled:hover:inset-ring-(--button-hover-border)",
  "not-data-disabled:active:inset-ring not-data-disabled:active:inset-ring-(--button-hover-border)",
  "data-disabled:bg-(--button-primary-bg-disabled) data-disabled:text-(--button-primary-fg-disabled)",
  "focus-visible:outline-(--button-primary-focus-ring)",
);

// The outline is an inset ring, like Figma's inside stroke, so it does not change the size.
const SECONDARY_COLORS = cx(
  "bg-(--button-secondary-bg) text-(--button-secondary-fg) inset-ring inset-ring-(--button-secondary-border)",
  "not-data-disabled:hover:bg-(--button-secondary-bg-hover) not-data-disabled:hover:text-(--button-secondary-fg-hover) not-data-disabled:hover:inset-ring-(--button-secondary-border-hover)",
  "not-data-disabled:active:bg-(--button-secondary-bg-hover) not-data-disabled:active:text-(--button-secondary-fg-hover) not-data-disabled:active:inset-ring-(--button-secondary-border-hover)",
  "data-disabled:bg-(--button-secondary-bg-disabled) data-disabled:text-(--button-secondary-fg-disabled) data-disabled:inset-ring-(--button-secondary-border-disabled)",
  "focus-visible:outline-(--button-secondary-focus-ring)",
);

// `compact`: 32px high with the 16px sides of the larger button, e.g. the outlined "View Full
// Details" in an open table row (UI – Dashboard, 2340:19828).
const SIZE_COMPACT =
  "min-h-(--button-sm-height) px-(--button-md-padding-x) py-(--button-sm-padding-y)";

const COLORS: Record<ButtonVariant, string> = {
  primary: PRIMARY_COLORS,
  secondary: SECONDARY_COLORS,
  tertiary: PRIMARY_COLORS,
};
const SIZES: Record<ButtonVariant, string> = {
  primary: SIZE_MD,
  secondary: SIZE_MD,
  tertiary: SIZE_SM,
};

/** The classes for a button of the given variant, for the rare element none of the components fit. */
export function buttonClassName({
  variant = "primary",
  fullWidth = false,
  compact = false,
  className,
}: {
  variant?: ButtonVariant;
  fullWidth?: boolean;
  compact?: boolean;
  className?: string;
} = {}): string {
  return cx(
    BASE,
    compact && variant !== "tertiary" ? SIZE_COMPACT : SIZES[variant],
    COLORS[variant],
    fullWidth && "w-full",
    className,
  );
}

function isAriaDisabled(value: unknown): boolean {
  return value === true || value === "true";
}

interface ButtonOwnProps {
  /** Figma "Type". Defaults to primary. */
  variant?: ButtonVariant;
  /** Figma "Icon": a chevron before (left) or after (right) the label. */
  chevron?: ChevronDirection;
  /** An icon before the label, e.g. the 16/filter glyph on "Filter By" (UI – Dashboard). */
  icon?: ComponentType<IconProps>;
  /** Stretch to the width of the container. */
  fullWidth?: boolean;
  /** 32px high instead of 44 (Primary and Secondary; Tertiary is 32px already). */
  compact?: boolean;
  children: ReactNode;
}

function ButtonContent({
  chevron,
  icon: Icon,
  children,
}: Pick<ButtonOwnProps, "chevron" | "icon" | "children">) {
  return (
    <>
      {Icon && <Icon />}
      {chevron === "left" && (
        <Chevron direction="left" className="size-(--button-icon-size) shrink-0" />
      )}
      {children}
      {chevron === "right" && (
        <Chevron direction="right" className="size-(--button-icon-size) shrink-0" />
      )}
    </>
  );
}

export type ButtonProps = ButtonOwnProps & Omit<ComponentPropsWithRef<"button">, "children">;

export function Button({
  variant = "primary",
  chevron,
  icon,
  fullWidth,
  compact,
  type = "button",
  disabled,
  className,
  children,
  ...rest
}: ButtonProps) {
  const looksDisabled = disabled || isAriaDisabled(rest["aria-disabled"]);
  return (
    <button
      {...rest}
      type={type}
      disabled={disabled}
      data-variant={variant}
      data-disabled={looksDisabled ? "" : undefined}
      className={buttonClassName({ variant, fullWidth, compact, className })}
    >
      <ButtonContent chevron={chevron} icon={icon}>
        {children}
      </ButtonContent>
    </button>
  );
}

export type ButtonAnchorProps = ButtonOwnProps &
  Omit<ComponentPropsWithRef<"a">, "children"> & {
    /** Renders without an href and ignores clicks; announced as a disabled link. */
    disabled?: boolean;
    /**
     * Without an href, show the button as unavailable with this note under it
     * (for a destination whose URL is not configured yet).
     */
    unavailableHint?: string;
    /** Open in a new tab. Defaults to true for https:, http: and mailto: links. */
    newTab?: boolean;
    /** Screen-reader text for links that open in a new tab. */
    newTabLabel?: string;
  };

function preventDefault(event: MouseEvent) {
  event.preventDefault();
}

export function ButtonAnchor({
  variant = "primary",
  chevron,
  icon,
  fullWidth,
  compact,
  disabled,
  unavailableHint,
  newTab,
  newTabLabel = NEW_TAB_LABEL,
  href,
  onClick,
  className,
  children,
  ...rest
}: ButtonAnchorProps) {
  const hintId = useId();
  const unavailable = !href && Boolean(unavailableHint);
  const off = disabled || unavailable;
  const opensNewTab = !off && (newTab ?? (href ? /^(https?:|mailto:)/i.test(href) : false));
  const anchor = (
    <a
      {...rest}
      href={off ? undefined : href}
      onClick={off ? preventDefault : onClick}
      role={off ? "link" : rest.role}
      aria-disabled={off || undefined}
      aria-describedby={unavailable ? hintId : rest["aria-describedby"]}
      {...(opensNewTab ? { target: "_blank", rel: "noopener noreferrer" } : {})}
      data-variant={variant}
      data-disabled={off ? "" : undefined}
      className={buttonClassName({ variant, fullWidth, compact, className })}
    >
      <ButtonContent chevron={chevron} icon={icon}>
        {children}
      </ButtonContent>
      {opensNewTab && <span className="sr-only"> {newTabLabel}</span>}
    </a>
  );
  if (!unavailable) return anchor;
  return (
    <span className={cx("flex flex-col gap-1", fullWidth && "w-full")}>
      {anchor}
      <span id={hintId} className="type-body-s text-content-muted">
        {unavailableHint}
      </span>
    </span>
  );
}

/** A TanStack Router link styled as a button: `<ButtonLink to="/onboarding">`. */
export const ButtonLink = createLink(ButtonAnchor);
