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
// Every value comes from the --button-* tokens in @lasso/design-tokens.

import { createLink } from "@tanstack/react-router";
import type { ComponentPropsWithRef, MouseEvent, ReactNode } from "react";
import { Chevron, type ChevronDirection } from "./Chevron";
import { cx } from "./cx";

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

const VARIANTS: Record<ButtonVariant, string> = {
  primary: cx(SIZE_MD, PRIMARY_COLORS),
  secondary: cx(SIZE_MD, SECONDARY_COLORS),
  tertiary: cx(SIZE_SM, PRIMARY_COLORS),
};

/** The classes for a button of the given variant, for the rare element none of the components fit. */
export function buttonClassName({
  variant = "primary",
  className,
}: { variant?: ButtonVariant; className?: string } = {}): string {
  return cx(BASE, VARIANTS[variant], className);
}

interface ButtonOwnProps {
  /** Figma "Type". Defaults to primary. */
  variant?: ButtonVariant;
  /** Figma "Icon": a chevron before (left) or after (right) the label. */
  chevron?: ChevronDirection;
  children: ReactNode;
}

function ButtonContent({ chevron, children }: Pick<ButtonOwnProps, "chevron" | "children">) {
  return (
    <>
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
  type = "button",
  disabled,
  className,
  children,
  ...rest
}: ButtonProps) {
  return (
    <button
      {...rest}
      type={type}
      disabled={disabled}
      data-variant={variant}
      data-disabled={disabled ? "" : undefined}
      className={buttonClassName({ variant, className })}
    >
      <ButtonContent chevron={chevron}>{children}</ButtonContent>
    </button>
  );
}

export type ButtonAnchorProps = ButtonOwnProps &
  Omit<ComponentPropsWithRef<"a">, "children"> & {
    /** Renders without an href and ignores clicks; announced as a disabled link. */
    disabled?: boolean;
  };

function preventDefault(event: MouseEvent) {
  event.preventDefault();
}

export function ButtonAnchor({
  variant = "primary",
  chevron,
  disabled,
  href,
  onClick,
  className,
  children,
  ...rest
}: ButtonAnchorProps) {
  return (
    <a
      {...rest}
      href={disabled ? undefined : href}
      onClick={disabled ? preventDefault : onClick}
      role={disabled ? "link" : rest.role}
      aria-disabled={disabled || undefined}
      data-variant={variant}
      data-disabled={disabled ? "" : undefined}
      className={buttonClassName({ variant, className })}
    >
      <ButtonContent chevron={chevron}>{children}</ButtonContent>
    </a>
  );
}

/** A TanStack Router link styled as a button: `<ButtonLink to="/onboarding">`. */
export const ButtonLink = createLink(ButtonAnchor);
