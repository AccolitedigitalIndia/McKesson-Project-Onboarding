// Author: Mehzabeen Malik
//
// Design system "Radio Box Selection" (7422:2897): a choice shown as a card,
// with a title, an optional tag ("Recommended"), a description and a 16px
// radio at the top right. The whole card is the click target.
//
//   <RadioCardGroup name="method" legend="Sign-in method" value={v} onChange={setV}>
//     <RadioCard value="passkey" title="Passkey" tag="Recommended" description="…" />
//     <RadioCard value="password" title="Password" description="…" />
//   </RadioCardGroup>
//
// States, as in Figma:
//   Default   1px gray-60 border
//   Hover     off-blue fill, 2px gray-60 border
//   Selected  2px Link Blue border, blue dot
//   Error     1.5px red border and radio (the group's `invalid` or `errorText`)
//   Disabled  navy-20 border and text
//   Focus     2px navy ring, 2px out (keyboard focus)
//
// Native radio inputs underneath, so arrow keys move between the cards and the
// group submits with a form. Every value comes from the --radio-card-*,
// --radio-* and --tag-* tokens in @mckesson/design-tokens.

import { createContext, useContext, useId, type ReactNode } from "react";
import { cx } from "./cx";

interface GroupContext {
  name: string;
  value: string | null | undefined;
  onChange: (value: string) => void;
  invalid: boolean;
}

const RadioCardContext = createContext<GroupContext | null>(null);

export interface RadioCardGroupProps<T extends string> {
  /** The radios' shared name (and the form field name). */
  name: string;
  /** What is being chosen; read first by screen readers. */
  legend: ReactNode;
  /** Visually hide the legend (it stays available to screen readers). */
  hideLegend?: boolean;
  /** The selected card's value, or null for none. */
  value: T | null | undefined;
  onChange: (value: T) => void;
  /** Red outlines without a message. */
  invalid?: boolean;
  /** A message under the cards; turns them red. */
  errorText?: string;
  className?: string;
  /** RadioCards, and anything that belongs between them (e.g. an Alert). */
  children: ReactNode;
}

export function RadioCardGroup<T extends string>({
  name,
  legend,
  hideLegend,
  value,
  onChange,
  invalid,
  errorText,
  className,
  children,
}: RadioCardGroupProps<T>) {
  const errorId = useId();
  return (
    <fieldset
      className={cx("flex flex-col gap-3", className)}
      aria-describedby={errorText ? errorId : undefined}
    >
      <legend className={cx("type-body-s text-(--radio-card-body) mb-2", hideLegend && "sr-only")}>
        {legend}
      </legend>
      <RadioCardContext.Provider
        value={{
          name,
          value,
          onChange: onChange as (value: string) => void,
          invalid: Boolean(invalid || errorText),
        }}
      >
        {children}
      </RadioCardContext.Provider>
      {errorText && (
        <p id={errorId} role="alert" className="type-body-s text-(--field-error-fg)">
          {errorText}
        </p>
      )}
    </fieldset>
  );
}

export interface RadioCardProps {
  value: string;
  /** The radio's accessible name. */
  title: string;
  /** A short tag after the title ("Recommended"); read as part of the description. */
  tag?: string;
  description?: ReactNode;
  disabled?: boolean;
  /** Ids of more elements that describe this choice (e.g. an alert about it). */
  describedBy?: string;
}

export function RadioCard({
  value,
  title,
  tag,
  description,
  disabled,
  describedBy,
}: RadioCardProps) {
  const group = useContext(RadioCardContext);
  const id = useId();
  if (!group) throw new Error("RadioCard must be inside a RadioCardGroup");
  const checked = group.value === value;
  const red = group.invalid && !disabled;
  const ids = {
    input: `${id}-input`,
    title: `${id}-title`,
    tag: `${id}-tag`,
    description: `${id}-description`,
  };
  const fg = (enabled: string) => (disabled ? "text-(--radio-card-fg-disabled)" : enabled);

  return (
    <label
      htmlFor={ids.input}
      data-checked={checked ? "" : undefined}
      data-disabled={disabled ? "" : undefined}
      className={cx(
        // Figma's 16px padding is measured from the outer edge, over the 1px border.
        "rounded-(--radio-card-radius) relative flex items-start justify-between gap-4 border p-[15px] transition-colors duration-150 motion-reduce:transition-none",
        "has-focus-visible:outline-(length:--field-focus-ring-width) has-focus-visible:outline-offset-(--field-focus-ring-offset) has-focus-visible:outline-(--field-focus-ring)",
        // Thicker borders are an inset ring added to the 1px border, so nothing shifts.
        disabled
          ? "border-(--radio-card-border-disabled) bg-(--radio-card-bg) cursor-not-allowed"
          : red
            ? "border-(--radio-card-border-error) inset-ring-[0.5px] inset-ring-(--radio-card-border-error) bg-(--radio-card-bg) hover:bg-(--radio-card-bg-hover) cursor-pointer"
            : checked
              ? "border-(--radio-card-border-selected) inset-ring inset-ring-(--radio-card-border-selected) bg-(--radio-card-bg) hover:bg-(--radio-card-bg-hover) cursor-pointer"
              : "border-(--radio-card-border) bg-(--radio-card-bg) hover:bg-(--radio-card-bg-hover) hover:inset-ring hover:inset-ring-(--radio-card-border) cursor-pointer",
      )}
    >
      <span className="flex min-w-0 flex-col gap-1">
        <span className="flex flex-wrap items-center gap-2">
          <span
            id={ids.title}
            className={cx("type-body-m font-semibold", fg("text-(--radio-card-title)"))}
          >
            {title}
          </span>
          {tag && (
            <span
              id={ids.tag}
              className={cx(
                "rounded-(--tag-radius) bg-(--tag-bg) px-1.5 py-0.5 text-xs/5 font-medium",
                fg("text-(--tag-fg)"),
              )}
            >
              {tag}
            </span>
          )}
        </span>
        {description && (
          <span id={ids.description} className={cx("type-body-m", fg("text-(--radio-card-body)"))}>
            {description}
          </span>
        )}
      </span>
      <span className="relative mt-1 flex shrink-0">
        <input
          id={ids.input}
          type="radio"
          name={group.name}
          value={value}
          checked={checked}
          disabled={disabled}
          onChange={() => group.onChange(value)}
          aria-labelledby={ids.title}
          aria-describedby={
            [tag && ids.tag, description && ids.description, describedBy]
              .filter(Boolean)
              .join(" ") || undefined
          }
          className={cx(
            "size-(--radio-size) bg-(--radio-card-bg) peer m-0 appearance-none rounded-full outline-none",
            disabled
              ? "border-(--radio-card-border-disabled) cursor-not-allowed border-[0.5px]"
              : red
                ? "border-(--radio-card-border-error) cursor-pointer border-[1.5px]"
                : "border-(--radio-border) cursor-pointer border-[0.5px]",
          )}
        />
        {/* Selected: the 16px ring is filled Link Blue with an 8px white centre (DS 7422:2897). */}
        <span
          aria-hidden="true"
          className="bg-(--radio-selected) peer-disabled:bg-(--radio-card-border-disabled) pointer-events-none absolute inset-0 hidden place-items-center rounded-full peer-checked:grid"
        >
          <span className="size-2 rounded-full bg-white" />
        </span>
      </span>
    </label>
  );
}
