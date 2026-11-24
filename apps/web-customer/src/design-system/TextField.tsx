import { forwardRef, useState, type InputHTMLAttributes, type ReactNode } from "react";

export interface TextFieldProps extends InputHTMLAttributes<HTMLInputElement> {
  id: string;
  label: string;
  invalid?: boolean;
  trailing?: ReactNode;
  // Error state (Figma 1:1709): red border, label on the border, alert icon,
  // and this text under the field (announced with the field).
  errorText?: string;
  // "inline" (default): the error text takes space under the field.
  // "overlay": as in the sign-in design, it sits in the gap under the field
  // without moving anything; only use it with at least 24px below the field.
  errorPlacement?: "inline" | "overlay";
}

// Figma "Forms / Inline Fields" (1:49), outlined, 44px tall in every state.
// Empty and unfocused, the label sits inside like a placeholder; on focus,
// once filled, or in the error state it moves onto the top border.
//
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
    <div className="relative w-full">
      <div
        className={[
          "rounded-input relative flex h-11 items-center gap-2 bg-white",
          // Thicker borders (focus 2px, error 1.5px) take the difference from
          // the padding so the text never shifts between states.
          red
            ? "border-error-red border-[1.5px] pl-[19.5px] pr-[15.5px]"
            : "border-gray-80 focus-within:border-primary border pl-5 pr-4 focus-within:border-2 focus-within:pl-[19px] focus-within:pr-[15px]",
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
            "text-navy-100 placeholder:text-navy-100/40 type-body-l peer min-w-0 flex-1 bg-transparent outline-none",
            className ?? "",
          ].join(" ")}
        />
        <label
          htmlFor={id}
          className={[
            "type-body-s absolute -top-[10.5px] left-[13.5px] bg-white px-1.5 py-0.5 transition-all duration-150 motion-reduce:transition-none",
            red ? "text-error-red" : "text-navy-80",
            labelAlwaysUp
              ? ""
              : "peer-[:placeholder-shown:not(:focus)]:left-[15px] peer-[:placeholder-shown:not(:focus)]:top-1/2 peer-[:placeholder-shown:not(:focus)]:-translate-y-1/2 peer-[:placeholder-shown:not(:focus)]:py-0 peer-[:placeholder-shown:not(:focus)]:text-base peer-[:placeholder-shown:not(:focus)]:leading-6",
          ].join(" ")}
        >
          {label}
        </label>
        {trailing}
        {hasError && (
          // Figma 1:1717: a 17px circle-exclamation centred in a 24px slot.
          <span aria-hidden="true" className="flex size-6 shrink-0 items-center justify-center">
            <img
              src="/images/icon-circle-exclamation.svg"
              alt=""
              width={17}
              height={17}
              className="size-[17px]"
            />
          </span>
        )}
      </div>
      {hasError && (
        <p
          id={errorId}
          role="alert"
          className={[
            "text-error-red type-body-s pl-[18.5px]",
            errorPlacement === "overlay"
              ? "absolute left-0 right-0 top-[calc(100%+5.5px)]"
              : "mt-[5.5px]",
          ].join(" ")}
        >
          {errorText}
        </p>
      )}
    </div>
  );
});

// A password field with an eye toggle in the field's icon slot (Figma
// 1:1213: Font Awesome eye-slash while hidden, Link Blue, 24px slot).
// showLabel/hideLabel name the toggle for screen readers.
export const PasswordField = forwardRef<
  HTMLInputElement,
  Omit<TextFieldProps, "type" | "trailing"> & { showLabel: string; hideLabel: string }
>(function PasswordField({ showLabel, hideLabel, ...props }, ref) {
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
          className="focus-visible:ring-primary flex size-6 shrink-0 cursor-pointer items-center justify-center rounded-sm focus-visible:outline-none focus-visible:ring-2"
        >
          {visible ? (
            <img
              src="/images/icon-eye.svg"
              alt=""
              width={19.26}
              height={14.88}
              className="h-[14.88px] w-[19.26px]"
            />
          ) : (
            <img
              src="/images/icon-eye-slash.svg"
              alt=""
              width={21.71}
              height={17.46}
              className="h-[17.46px] w-[21.71px]"
            />
          )}
        </button>
      }
    />
  );
});
