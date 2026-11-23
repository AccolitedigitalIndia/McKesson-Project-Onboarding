import {
  forwardRef,
  useEffect,
  useId,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ComponentPropsWithRef,
  type InputHTMLAttributes,
  type ReactNode,
} from "react";

import { LINK_UNAVAILABLE, NEW_TAB } from "../../content/signinCopy";

// Shared sign-in controls styled from the branded design (418:1712).

export function SignInHeading({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  // Move focus to the heading when a step's screen appears, so screen readers
  // announce the new step (WCAG 2.4.3). Screens with a field focus that instead.
  useEffect(() => {
    if (!document.activeElement || document.activeElement === document.body) {
      ref.current?.focus();
    }
  }, []);
  return (
    <h1 ref={ref} tabIndex={-1} className="text-slate text-2xl font-medium leading-8 outline-none">
      {children}
    </h1>
  );
}

export function SignInIntro({ children }: { children: ReactNode }) {
  return <p className="text-slate-80 text-sm leading-6">{children}</p>;
}

// React 19 passes `ref` as a normal prop, so callers can focus the button.
interface SignInButtonProps extends ComponentPropsWithRef<"button"> {
  variant?: "primary" | "secondary";
}

export function SignInButton({ variant = "primary", className, ...props }: SignInButtonProps) {
  return (
    <button
      type="button"
      {...props}
      className={[
        "rounded-button text-slate focus-visible:ring-primary flex h-10 w-full items-center justify-center px-4 text-sm font-medium leading-6 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60 aria-disabled:cursor-not-allowed aria-disabled:opacity-60",
        variant === "primary"
          ? "bg-signin-cta hover:bg-signin-cta-hover"
          : "border-signin-cta hover:bg-signin-bg border bg-white",
        className ?? "",
      ].join(" ")}
    />
  );
}

// An <a> styled as a button (for configured external destinations). If
// McKesson has not supplied the URL yet (TBC), it renders as an unavailable
// button with a short note rather than a dead link.
export function SignInButtonLink({
  href,
  children,
  variant = "secondary",
}: {
  href: string | undefined;
  children: ReactNode;
  variant?: "primary" | "secondary";
}) {
  const hintId = useId();
  const classes = [
    "rounded-button text-slate focus-visible:ring-primary flex h-10 w-full items-center justify-center px-4 text-sm font-medium leading-6 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2",
    variant === "primary"
      ? "bg-signin-cta hover:bg-signin-cta-hover"
      : "border-signin-cta hover:bg-signin-bg border bg-white",
  ].join(" ");
  if (!href) {
    return (
      <span className="flex w-full flex-col gap-1">
        <button
          type="button"
          aria-disabled="true"
          aria-describedby={hintId}
          className={`${classes} cursor-not-allowed opacity-60`}
        >
          {children}
        </button>
        <span id={hintId} className="text-text-legal text-xs">
          {LINK_UNAVAILABLE}
        </span>
      </span>
    );
  }
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className={classes}>
      {children}
      <span className="sr-only"> {NEW_TAB}</span>
    </a>
  );
}

// Inline text button in Link Blue ("Use a different email", "Resend").
export function TextButton(props: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...props}
      className="text-primary hover:text-primary-hover focus-visible:ring-primary cursor-pointer rounded-sm text-sm font-medium leading-6 focus-visible:outline-none focus-visible:ring-2 disabled:cursor-not-allowed disabled:opacity-60 aria-disabled:cursor-not-allowed aria-disabled:opacity-60"
    />
  );
}

export function SignInAlert({ id, children }: { id?: string; children: ReactNode }) {
  return (
    <div
      id={id}
      role="alert"
      className="bg-error-bg text-error-text flex items-start gap-2.5 rounded-lg px-3.5 py-3 text-sm leading-5"
    >
      <span
        aria-hidden="true"
        className="bg-error mt-0.5 flex size-4 shrink-0 items-center justify-center rounded text-[10px] font-bold text-white"
      >
        !
      </span>
      <p>{children}</p>
    </div>
  );
}

export function SignInStatus({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="text-slate text-sm leading-6">
      {children}
    </p>
  );
}

interface SignInFieldProps extends InputHTMLAttributes<HTMLInputElement> {
  id: string;
  label: string;
  invalid?: boolean;
  trailing?: ReactNode;
  // Error state from Figma 431:1973: outlined in red, label on the border,
  // warning icon, and this text under the field (announced with the field).
  errorText?: string;
}

// "Forms / Inline Fields" (431:2052, used in 431:2128): an outlined field.
// Empty and unfocused, the label sits inside like a placeholder; on focus,
// once filled, or in the error state it moves onto the top border.
export const SignInField = forwardRef<HTMLInputElement, SignInFieldProps>(function SignInField(
  { id, label, invalid, trailing, className, errorText, placeholder, ...props },
  ref,
) {
  // One element tree for every state (only classes and extras change), so
  // the input never remounts and keeps focus while the error clears.
  const errorId = `${id}-error`;
  const hasError = Boolean(errorText);
  const red = hasError || Boolean(invalid);
  // With a real placeholder the label has to stay on the border.
  const labelAlwaysUp = hasError || Boolean(placeholder);
  const describedBy =
    [hasError ? errorId : undefined, props["aria-describedby"]].filter(Boolean).join(" ") ||
    undefined;
  return (
    <div className="flex flex-col gap-1">
      <div
        className={[
          "relative flex items-center gap-2 rounded-lg bg-white",
          // 2px borders (focus, error) take 1px from the padding so the
          // field keeps the same size in every state.
          red
            ? "border-error-red border-2 py-[11px] pl-5 pr-4"
            : "border-gray-80 focus-within:border-primary border py-3 pl-[21px] pr-[17px] focus-within:border-2 focus-within:py-[11px] focus-within:pl-5 focus-within:pr-4",
        ].join(" ")}
      >
        <input
          ref={ref}
          id={id}
          {...props}
          // " " keeps :placeholder-shown working for the floating label.
          placeholder={placeholder ?? " "}
          aria-invalid={red || undefined}
          aria-describedby={describedBy}
          className={[
            "text-slate placeholder:text-slate/40 peer min-w-0 flex-1 bg-transparent text-base leading-6 outline-none",
            className ?? "",
          ].join(" ")}
        />
        <label
          htmlFor={id}
          className={[
            "absolute -top-[11px] left-[13px] bg-white px-1.5 text-xs leading-4 transition-all duration-150 motion-reduce:transition-none",
            red ? "text-error-red" : "text-slate-80",
            labelAlwaysUp
              ? ""
              : "peer-[:placeholder-shown:not(:focus)]:left-[15px] peer-[:placeholder-shown:not(:focus)]:top-1/2 peer-[:placeholder-shown:not(:focus)]:-translate-y-1/2 peer-[:placeholder-shown:not(:focus)]:text-base peer-[:placeholder-shown:not(:focus)]:leading-6",
          ].join(" ")}
        >
          {label}
        </label>
        {trailing}
        {hasError && (
          <img
            src="/images/error-warning.svg"
            alt=""
            aria-hidden="true"
            width={16}
            height={15}
            className="h-[15px] w-4 shrink-0"
          />
        )}
      </div>
      {hasError && (
        <p id={errorId} role="alert" className="text-error-red pl-[18px] text-xs leading-4">
          {errorText}
        </p>
      )}
    </div>
  );
});

// 3.1: password with a Show/Hide toggle.
export const PasswordField = forwardRef<
  HTMLInputElement,
  Omit<SignInFieldProps, "type" | "trailing"> & { showLabel: string; hideLabel: string }
>(function PasswordField({ showLabel, hideLabel, ...props }, ref) {
  const [visible, setVisible] = useState(false);
  return (
    <SignInField
      ref={ref}
      {...props}
      type={visible ? "text" : "password"}
      trailing={
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          aria-controls={props.id}
          className="text-primary hover:text-primary-hover focus-visible:ring-primary ml-2 cursor-pointer rounded-sm text-xs font-medium focus-visible:outline-none focus-visible:ring-2"
        >
          {visible ? hideLabel : showLabel}
        </button>
      }
    />
  );
});
