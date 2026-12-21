// Author: Mehzabeen Malik
//
// A multi-line field: the DS "Forms / Inline Fields" (7298:2838) field, taller. The design
// system file has no text area yet, so this one is the inline field's every state (hover, typing,
// error, disabled) and tokens, with the label always on the top border (a multi-line field has
// no single line for a resting label to sit on) and a resizable box of at least 120px.

import { forwardRef, type TextareaHTMLAttributes } from "react";
import { cx } from "./cx";
import { ErrorIcon } from "./icons";

export interface TextAreaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  id: string;
  label: string;
  /** Supporting text under the field ("Required. Shown to the new owner."). */
  helperText?: string;
  /** Error text under the field, in place of the helper text; turns the field red. */
  errorText?: string;
}

export const TextArea = forwardRef<HTMLTextAreaElement, TextAreaProps>(function TextArea(
  { id, label, helperText, errorText, className, disabled, rows = 4, ...props },
  ref,
) {
  const errorId = `${id}-error`;
  const helperId = `${id}-helper`;
  const red = Boolean(errorText);
  const showHelper = !red && Boolean(helperText);
  const describedBy =
    [red ? errorId : undefined, showHelper ? helperId : undefined, props["aria-describedby"]]
      .filter(Boolean)
      .join(" ") || undefined;
  return (
    <div className="group/field relative w-full">
      <div
        className={cx(
          "rounded-(--field-radius) bg-(--field-bg) relative flex border pb-2 pl-[19px] pr-[15px] pt-3",
          // Keyboard focus shows whatever the border says (an error keeps its red border).
          "has-[:focus-visible]:outline-(--control-focus-ring) has-[:focus-visible]:outline-1 has-[:focus-visible]:outline-offset-1",
          red
            ? "border-(--field-border-error) inset-ring-[0.5px] inset-ring-(--field-border-error)"
            : disabled
              ? "border-(--field-border-disabled) cursor-not-allowed"
              : "border-(--field-border) hover:border-(--field-border-hover) focus-within:border-(--field-border-focus) focus-within:hover:border-(--field-border-focus) focus-within:inset-ring-[0.5px] focus-within:inset-ring-(--field-border-focus)",
        )}
      >
        <textarea
          ref={ref}
          id={id}
          rows={rows}
          {...props}
          disabled={disabled}
          aria-invalid={red || undefined}
          aria-describedby={describedBy}
          className={cx(
            "type-body-l min-h-(--text-area-min-height) min-w-0 flex-1 resize-y bg-transparent outline-none",
            disabled ? "text-(--field-fg-disabled) cursor-not-allowed" : "text-(--field-fg)",
            className,
          )}
        />
        <label
          htmlFor={id}
          className={cx(
            "type-body-s bg-(--field-bg) absolute -top-[10px] left-[14px] px-1.5 py-0.5",
            red
              ? "text-(--field-error-fg)"
              : disabled
                ? "text-(--field-fg-disabled)"
                : "text-(--field-label) group-focus-within/field:text-(--field-label-focus)",
          )}
        >
          {label}
        </label>
        {red && <ErrorIcon className="text-(--field-error-fg) mt-0.5 shrink-0" />}
      </div>
      {red && (
        <p id={errorId} role="alert" className="type-body-s text-(--field-error-fg) mt-1 pl-5">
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
