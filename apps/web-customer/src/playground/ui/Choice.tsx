import { createContext, useContext, useId, type ReactNode } from "react";
import { cx } from "./common";

interface Ctx {
  name: string;
  value: string | null;
  onChange: (v: string) => void;
  invalid: boolean;
}
const ChoiceContext = createContext<Ctx | null>(null);

/**
 * One compact single-choice control for the whole playground. Same 44px row, border, radius and
 * regular-weight text as the design-system text field, so choices and fields look like one form.
 */
export function ChoiceGroup({
  name,
  legend,
  hideLegend,
  value,
  onChange,
  errorText,
  row,
  className,
  children,
}: {
  name: string;
  legend: ReactNode;
  hideLegend?: boolean;
  value: string | null | undefined;
  onChange: (v: string) => void;
  errorText?: string;
  /** Lay short choices out side by side from the sm breakpoint. */
  row?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const errorId = useId();
  return (
    <fieldset
      className={cx("flex w-full min-w-0 max-w-md flex-col gap-1.5", className)}
      aria-describedby={errorText ? errorId : undefined}
    >
      <legend className={cx("type-body-s text-(--field-label) mb-1.5", hideLegend && "sr-only")}>
        {legend}
      </legend>
      <ChoiceContext.Provider
        value={{ name, value: value ?? null, onChange, invalid: Boolean(errorText) }}
      >
        <div className={cx("flex flex-col gap-1.5", row && "sm:flex-row sm:flex-wrap")}>
          {children}
        </div>
      </ChoiceContext.Provider>
      {errorText && (
        <p id={errorId} role="alert" className="type-body-s text-(--field-error-fg)">
          {errorText}
        </p>
      )}
    </fieldset>
  );
}

export function Choice({
  value,
  title,
  description,
  tag,
  describedBy,
}: {
  value: string;
  title: string;
  description?: ReactNode;
  tag?: string;
  describedBy?: string;
}) {
  const g = useContext(ChoiceContext);
  if (!g) throw new Error("Choice must be inside a ChoiceGroup");
  const checked = g.value === value;
  return (
    <label
      className={cx(
        "rounded-(--field-radius) type-body-m bg-(--field-bg) text-(--field-fg) hover:border-(--field-border-hover) has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-(--field-border-focus) flex min-h-11 cursor-pointer items-center gap-3 border px-4 py-2",
        g.invalid
          ? "border-(--field-border-error)"
          : checked
            ? "border-(--field-border-focus) inset-ring-[0.5px] inset-ring-(--field-border-focus)"
            : "border-(--field-border)",
      )}
    >
      <input
        type="radio"
        name={g.name}
        value={value}
        checked={checked}
        onChange={() => g.onChange(value)}
        aria-describedby={describedBy}
        className="accent-(--field-border-focus) size-4 shrink-0"
      />
      <span className="flex min-w-0 flex-col">
        <span className="flex flex-wrap items-center gap-2">
          {title}
          {tag && (
            <span className="rounded-(--tag-radius) bg-(--tag-bg) text-(--tag-fg) px-1.5 py-0.5 text-xs/5 font-medium">
              {tag}
            </span>
          )}
        </span>
        {description && <span className="type-body-s text-(--field-label)">{description}</span>}
      </span>
    </label>
  );
}
