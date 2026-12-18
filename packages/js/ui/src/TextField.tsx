// Author: Mehzabeen Malik
//
// Design system "Forms / Inline Fields" (7298:2838): an outlined 44px field.
// Empty and unfocused, the label sits inside like a placeholder; on focus,
// once filled, or in the error state it moves onto the top border. Supporting
// text sits 4px under the field.
//
// States, as in Figma:
//   Default   gray-60 border, label inside
//   Hover     gray-100 border
//   Typing    ("Active-Focus") 1.5px McKesson Blue border, navy label and text
//   Error     1.5px red border, red label and message, error icon
//   Disabled  navy-20 border and text, lock icon
//   Valid     (status="valid") check icon, navy; ("success") teal
//
// Every value comes from the --field-* tokens in @onboard/design-tokens.

import { forwardRef, useState, type InputHTMLAttributes, type ReactNode } from "react";
import { cx } from "./cx";
import { CheckIcon, ErrorIcon, LockIcon, VisibilityIcon, VisibilityOffIcon } from "./icons";

export interface TextFieldProps extends InputHTMLAttributes<HTMLInputElement> {
  id: string;
  label: string;
  /** Red outline without an error message (e.g. a sibling shows the message). */
  invalid?: boolean;
  /** Content at the right of the field, before the state icon (e.g. a toggle). */
  trailing?: ReactNode;
  /**
   * The label is read by screen readers but not shown. Use it when a heading right above the
   * field already asks the question (one question per page), so the words are not repeated.
   */
  labelHidden?: boolean;
  /** Supporting text under the field ("Please provide your first name"). */
  helperText?: string;
  /** Error text under the field, in place of the helper text; turns the field red. */
  errorText?: string;
  /**
   * "inline" (default): the text under the field takes space.
   * "overlay": the error text sits in the gap under the field without moving
   * anything, as in the sign-in design; only use it with 24px or more below.
   */
  errorPlacement?: "inline" | "overlay";
  /** A check after the value: "valid" (navy) or "success" (teal). Ignored with an error. */
  status?: "valid" | "success";
}

export const TextField = forwardRef<HTMLInputElement, TextFieldProps>(function TextField(
  {
    id,
    label,
    labelHidden,
    invalid,
    trailing,
    className,
    helperText,
    errorText,
    errorPlacement = "inline",
    status,
    placeholder,
    disabled,
    ...props
  },
  ref,
) {
  // One element tree for every state (only classes and extras change), so the
  // input never remounts and keeps focus while the error clears.
  const errorId = `${id}-error`;
  const helperId = `${id}-helper`;
  const hasError = Boolean(errorText);
  const red = hasError || Boolean(invalid);
  const showHelper = !hasError && Boolean(helperText);
  // With a real placeholder the label has to stay on the border.
  const labelAlwaysUp = hasError || Boolean(placeholder);
  const describedBy =
    [hasError ? errorId : undefined, showHelper ? helperId : undefined, props["aria-describedby"]]
      .filter(Boolean)
      .join(" ") || undefined;

  let stateIcon: ReactNode = null;
  if (hasError) {
    stateIcon = <ErrorIcon className="text-(--field-error-fg) shrink-0" />;
  } else if (disabled) {
    stateIcon = <LockIcon className="text-(--field-fg-disabled) shrink-0" />;
  } else if (status === "success") {
    stateIcon = <CheckIcon className="text-(--field-check-success) shrink-0" />;
  } else if (status === "valid") {
    stateIcon = (
      <CheckIcon className="text-(--field-check) group-focus-within/field:text-(--field-label-focus) shrink-0" />
    );
  }

  return (
    <div className="group/field relative w-full">
      <div
        className={cx(
          // Figma's strokes are inside the frame: 20px from the outer edge to the
          // text is 19px of padding plus the 1px border.
          "h-(--field-height) rounded-(--field-radius) bg-(--field-bg) relative flex items-center gap-2 border pl-[19px] pr-[15px]",
          // The 1.5px states add a 0.5px inset ring to the 1px border, so the
          // text never shifts between states.
          red
            ? "border-(--field-border-error) inset-ring-[0.5px] inset-ring-(--field-border-error)"
            : disabled
              ? "border-(--field-border-disabled) cursor-not-allowed"
              : "border-(--field-border) hover:border-(--field-border-hover) focus-within:border-(--field-border-focus) focus-within:hover:border-(--field-border-focus) focus-within:inset-ring-[0.5px] focus-within:inset-ring-(--field-border-focus)",
        )}
      >
        <input
          ref={ref}
          id={id}
          {...props}
          disabled={disabled}
          // " " keeps :placeholder-shown working for the floating label.
          placeholder={placeholder ?? " "}
          aria-invalid={red || undefined}
          aria-describedby={describedBy}
          className={cx(
            "type-body-l placeholder:text-(--field-label) peer min-w-0 flex-1 bg-transparent outline-none",
            disabled ? "text-(--field-fg-disabled) cursor-not-allowed" : "text-(--field-fg)",
            className,
          )}
        />
        <label
          htmlFor={id}
          className={cx(
            labelHidden && "sr-only",
            // Floated: Figma "Small input", 15px from the outer edge, 9px above it.
            !labelHidden &&
              "type-body-s bg-(--field-bg) absolute -top-[10px] left-[14px] px-1.5 py-0.5 transition-all duration-150 motion-reduce:transition-none",
            !labelHidden &&
              (red
                ? "text-(--field-error-fg)"
                : disabled
                  ? "text-(--field-fg-disabled)"
                  : "text-(--field-label) group-focus-within/field:text-(--field-label-focus)"),
            // Resting: the input's text style and position (20px from the outer edge).
            !labelHidden &&
              !labelAlwaysUp &&
              "peer-[:placeholder-shown:not(:focus)]:text-body-l peer-[:placeholder-shown:not(:focus)]:left-[13px] peer-[:placeholder-shown:not(:focus)]:top-1/2 peer-[:placeholder-shown:not(:focus)]:-translate-y-1/2 peer-[:placeholder-shown:not(:focus)]:py-0",
          )}
        >
          {label}
        </label>
        {trailing}
        {stateIcon}
      </div>
      {hasError && (
        <p
          id={errorId}
          role="alert"
          className={cx(
            "type-body-s text-(--field-error-fg) pl-5",
            errorPlacement === "overlay" ? "absolute left-0 right-0 top-[calc(100%+4px)]" : "mt-1",
          )}
        >
          {errorText}
        </p>
      )}
      {showHelper && (
        <p
          id={helperId}
          className={cx(
            "type-body-s mt-1 pl-5",
            disabled
              ? "text-(--field-fg-disabled)"
              : "text-(--field-label) group-focus-within/field:text-(--field-label-focus)",
          )}
        >
          {helperText}
        </p>
      )}
    </div>
  );
});

export type PasswordFieldProps = Omit<TextFieldProps, "type" | "trailing" | "status"> & {
  /** Screen-reader name of the toggle while the password is hidden ("Show password"). */
  showLabel: string;
  /** Screen-reader name of the toggle while the password is shown ("Hide password"). */
  hideLabel: string;
};

// A hidden password, once typed (Figma 2526:3353): "•" bullets in Medium
// 24/32, 4px apart. text-security asks the browser for the bullet rather than
// whatever mask character it would pick; the empty field keeps the label style.
const MASKED = cx(
  "[-webkit-text-security:disc]",
  "not-placeholder-shown:text-(length:--field-mask-size) not-placeholder-shown:leading-(--field-mask-line-height)",
  "not-placeholder-shown:tracking-(--field-mask-tracking) not-placeholder-shown:font-medium",
);

/**
 * A password field with an eye toggle in the field's icon slot (Material
 * Symbols visibility_off while hidden, visibility while shown; Link Blue).
 * Hidden, the password shows as large dots; shown, as ordinary field text.
 */
export const PasswordField = forwardRef<HTMLInputElement, PasswordFieldProps>(
  function PasswordField({ showLabel, hideLabel, className, ...props }, ref) {
    const [visible, setVisible] = useState(false);
    return (
      <TextField
        ref={ref}
        {...props}
        className={cx(!visible && MASKED, className)}
        type={visible ? "text" : "password"}
        trailing={
          <button
            type="button"
            onClick={() => setVisible((v) => !v)}
            disabled={props.disabled}
            aria-controls={props.id}
            aria-label={visible ? hideLabel : showLabel}
            aria-pressed={visible}
            className="rounded-(--link-focus-radius) text-(--field-icon) focus-visible:outline-(length:--focus-ring-width) focus-visible:outline-(--link-focus-ring) flex size-6 shrink-0 cursor-pointer items-center justify-center disabled:hidden"
          >
            {visible ? <VisibilityIcon /> : <VisibilityOffIcon />}
          </button>
        }
      />
    );
  },
);
