// Author: Mehzabeen Malik
//
// Figma "CR - UI Sign In - Create Account", "Forms / Inline Fields" (1:49):
// an outlined 44px field. Empty and unfocused, the label sits inside like a
// placeholder; on focus, once filled, or in the error state it moves onto the
// top border. Error state (1:1709): red border, red label, circle-exclamation
// icon and the error text under the field, announced with it.
//
// Every value comes from the --field-* tokens in @lasso/design-tokens.

import { forwardRef, useState, type InputHTMLAttributes, type ReactNode } from "react";
import { cx } from "./cx";
import { CircleExclamationIcon, EyeIcon, EyeSlashIcon } from "./icons";

export interface TextFieldProps extends InputHTMLAttributes<HTMLInputElement> {
  id: string;
  label: string;
  /** Red outline without an error message (e.g. a sibling shows the message). */
  invalid?: boolean;
  /** Content at the right of the field, before the error icon (e.g. a toggle). */
  trailing?: ReactNode;
  /** Error text under the field; turns the field red. */
  errorText?: string;
  /**
   * "inline" (default): the error text takes space under the field.
   * "overlay": it sits in the gap under the field without moving anything, as
   * in the sign-in design; only use it with at least 24px below the field.
   */
  errorPlacement?: "inline" | "overlay";
}

export const TextField = forwardRef<HTMLInputElement, TextFieldProps>(function TextField(
  {
    id,
    label,
    invalid,
    trailing,
    className,
    errorText,
    errorPlacement = "inline",
    placeholder,
    ...props
  },
  ref,
) {
  // One element tree for every state (only classes and extras change), so the
  // input never remounts and keeps focus while the error clears.
  const errorId = `${id}-error`;
  const hasError = Boolean(errorText);
  const red = hasError || Boolean(invalid);
  // With a real placeholder the label has to stay on the border.
  const labelAlwaysUp = hasError || Boolean(placeholder);
  const describedBy =
    [hasError ? errorId : undefined, props["aria-describedby"]].filter(Boolean).join(" ") ||
    undefined;
  return (
    <div className="relative w-full">
      <div
        className={cx(
          "h-(--field-height) rounded-(--field-radius) bg-(--field-bg) relative flex items-center gap-2",
          // Thicker borders (focus 2px, error 1.5px) take the difference from the
          // padding so the text never shifts between states.
          red
            ? "border-(--field-border-error) border-[1.5px] pl-[19.5px] pr-[15.5px]"
            : "border-(--field-border) focus-within:border-(--field-border-focus) border pl-5 pr-4 focus-within:border-2 focus-within:pl-[19px] focus-within:pr-[15px]",
        )}
      >
        <input
          ref={ref}
          id={id}
          {...props}
          // " " keeps :placeholder-shown working for the floating label.
          placeholder={placeholder ?? " "}
          aria-invalid={red || undefined}
          aria-describedby={describedBy}
          className={cx(
            "type-body-l text-(--field-fg) placeholder:text-(--field-fg)/40 peer min-w-0 flex-1 bg-transparent outline-none",
            className,
          )}
        />
        <label
          htmlFor={id}
          className={cx(
            "type-body-s bg-(--field-bg) absolute -top-[10.5px] left-[13.5px] px-1.5 py-0.5 transition-all duration-150 motion-reduce:transition-none",
            red ? "text-(--field-error-fg)" : "text-(--field-label)",
            !labelAlwaysUp &&
              "peer-[:placeholder-shown:not(:focus)]:text-body-l peer-[:placeholder-shown:not(:focus)]:left-[15px] peer-[:placeholder-shown:not(:focus)]:top-1/2 peer-[:placeholder-shown:not(:focus)]:-translate-y-1/2 peer-[:placeholder-shown:not(:focus)]:py-0",
          )}
        >
          {label}
        </label>
        {trailing}
        {hasError && (
          // Figma 1:1717: a 17px glyph centred in a 24px slot.
          <span
            aria-hidden="true"
            className="text-(--field-error-fg) flex size-6 shrink-0 items-center justify-center"
          >
            <CircleExclamationIcon />
          </span>
        )}
      </div>
      {hasError && (
        <p
          id={errorId}
          role="alert"
          className={cx(
            "type-body-s text-(--field-error-fg) pl-[18.5px]",
            errorPlacement === "overlay"
              ? "absolute left-0 right-0 top-[calc(100%+5.5px)]"
              : "mt-[5.5px]",
          )}
        >
          {errorText}
        </p>
      )}
    </div>
  );
});

export type PasswordFieldProps = Omit<TextFieldProps, "type" | "trailing"> & {
  /** Screen-reader name of the toggle while the password is hidden ("Show password"). */
  showLabel: string;
  /** Screen-reader name of the toggle while the password is shown ("Hide password"). */
  hideLabel: string;
};

/**
 * A password field with an eye toggle in the field's icon slot (Figma 1:1213:
 * eye-slash while hidden, Link Blue, 24px slot).
 */
export const PasswordField = forwardRef<HTMLInputElement, PasswordFieldProps>(
  function PasswordField({ showLabel, hideLabel, ...props }, ref) {
    const [visible, setVisible] = useState(false);
    return (
      <TextField
        ref={ref}
        {...props}
        type={visible ? "text" : "password"}
        trailing={
          <button
            type="button"
            onClick={() => setVisible((v) => !v)}
            aria-controls={props.id}
            aria-label={visible ? hideLabel : showLabel}
            aria-pressed={visible}
            className="rounded-(--link-focus-radius) text-(--field-icon) focus-visible:outline-(length:--focus-ring-width) focus-visible:outline-(--link-focus-ring) flex size-6 shrink-0 cursor-pointer items-center justify-center"
          >
            {visible ? <EyeIcon /> : <EyeSlashIcon />}
          </button>
        }
      />
    );
  },
);
