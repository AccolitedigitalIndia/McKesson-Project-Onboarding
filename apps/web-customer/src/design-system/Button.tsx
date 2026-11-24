import { useId, type ComponentPropsWithRef, type ReactNode } from "react";
import { LINK_UNAVAILABLE, NEW_TAB } from "../content/signinCopy";

// Figma "Button" (CR - UI Sign In, 1:84): 44px pill, 14/24 medium navy text.
// primary: Light Blue 40 fill, navy text. secondary: white with a Link Blue
// border and Link Blue text (1:1217 "Use a passkey").
export type ButtonVariant = "primary" | "secondary";

const BASE =
  "rounded-button type-label-m flex h-11 w-full items-center justify-center px-4 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2";

const VARIANT: Record<ButtonVariant, string> = {
  primary: "bg-signin-cta text-navy-100 hover:bg-signin-cta-hover",
  secondary: "border border-link-blue-100 bg-white text-link-blue-100 hover:bg-signin-bg",
};

const DISABLED =
  "disabled:cursor-not-allowed disabled:opacity-60 aria-disabled:cursor-not-allowed aria-disabled:opacity-60";

export function buttonClasses(variant: ButtonVariant = "primary") {
  return `${BASE} ${VARIANT[variant]}`;
}

// React 19 passes `ref` as a normal prop, so callers can focus the button.
interface ButtonProps extends ComponentPropsWithRef<"button"> {
  variant?: ButtonVariant;
}

export function Button({ variant = "primary", className, ...props }: ButtonProps) {
  return (
    <button
      type="button"
      {...props}
      className={[buttonClasses(variant), DISABLED, className ?? ""].join(" ")}
    />
  );
}

// An external destination styled as a button. If the URL has not been
// supplied yet (TBC), it renders as an unavailable button with a short note
// rather than a dead link. External links open in a new tab.
export function ButtonLink({
  href,
  children,
  variant = "secondary",
}: {
  href: string | undefined;
  children: ReactNode;
  variant?: ButtonVariant;
}) {
  const hintId = useId();
  if (!href) {
    return (
      <span className="flex w-full flex-col gap-1">
        <button
          type="button"
          aria-disabled="true"
          aria-describedby={hintId}
          className={`${buttonClasses(variant)} cursor-not-allowed opacity-60`}
        >
          {children}
        </button>
        <span id={hintId} className="text-text-legal type-body-s">
          {LINK_UNAVAILABLE}
        </span>
      </span>
    );
  }
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className={buttonClasses(variant)}>
      {children}
      <span className="sr-only"> {NEW_TAB}</span>
    </a>
  );
}
