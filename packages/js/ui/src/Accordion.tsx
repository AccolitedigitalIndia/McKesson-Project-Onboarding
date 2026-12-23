// Author: Mehzabeen Malik
//
// Filter sections (Figma "UI – Dashboard" Filters, 2237:39893) and their check boxes:
//   AccordionSection  an M Semibold title, an optional count tag (choices made), and a 16px
//                     chevron (in a 32px toggle: Light Blue tint on hover, 1px Navy outline on focus); a 0.5px Blue · 20 rule under it
//   CheckboxGroup     Field/Check box rows (2153:104093): a 20px box, checked Link Blue with a
//                     white tick, M Regular Navy · 100 labels, 8px apart
// The toggle is a button with aria-expanded and aria-controls (WAI-ARIA accordion). Native
// check boxes, so Space toggles them and screen readers read them as usual. Values from the
// --accordion-*, --checkbox-* and --cc-divider tokens.

import { useId, type ReactNode } from "react";
import { CountTag } from "./Badges";
import { cx } from "./cx";
import { CheckGlyph, ChevronDownGlyph } from "./glyphs";

export interface AccordionSectionProps {
  title: string;
  open: boolean;
  onToggle: () => void;
  /** Choices made in this section, shown as a count tag next to the title. */
  count?: number;
  children: ReactNode;
}

export function AccordionSection({
  title,
  open,
  onToggle,
  count,
  children,
}: AccordionSectionProps) {
  const panelId = useId();
  const headingId = useId();
  return (
    <section className="border-(--cc-divider) flex flex-col gap-2 border-b-[0.5px] pb-4">
      <h3 id={headingId} className="m-0">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={onToggle}
          className="text-(--table-fg) group flex w-full cursor-pointer items-center justify-between gap-3 rounded-sm text-left text-sm font-semibold leading-6 focus-visible:outline-none"
        >
          <span className="flex items-center gap-2">
            {title}
            {count ? (
              <CountTag>
                {count}
                <span className="sr-only"> selected</span>
              </CountTag>
            ) : null}
          </span>
          <span
            aria-hidden="true"
            className="group-hover:bg-(--accordion-toggle-bg) group-focus-visible:outline-(--accordion-toggle-focus) text-(--accordion-toggle-fg) rounded-(--accordion-toggle-radius) -my-1 -mr-1 inline-flex size-8 items-center justify-center transition-colors group-focus-visible:outline-1"
          >
            <ChevronDownGlyph
              size={16}
              className={cx("transition-transform", open && "rotate-180")}
            />
          </span>
        </button>
      </h3>
      <div id={panelId} role="region" aria-labelledby={headingId} hidden={!open}>
        {children}
      </div>
    </section>
  );
}

export interface CheckboxOption<T extends string = string> {
  value: T;
  label: ReactNode;
}

export interface CheckboxGroupProps<T extends string = string> {
  /** The group's name for screen readers (the section title). */
  legend: string;
  options: CheckboxOption<T>[];
  values: readonly T[];
  onChange: (values: T[]) => void;
  /** An "All" row first: checked when nothing is chosen, and choosing it clears the rest. */
  allLabel?: string;
}

export function CheckboxGroup<T extends string>({
  legend,
  options,
  values,
  onChange,
  allLabel,
}: CheckboxGroupProps<T>) {
  const toggle = (v: T) =>
    onChange(values.includes(v) ? values.filter((x) => x !== v) : [...values, v]);
  return (
    <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
      <legend className="sr-only">{legend}</legend>
      {allLabel && (
        <Checkbox label={allLabel} checked={values.length === 0} onChange={() => onChange([])} />
      )}
      {options.map((o) => (
        <Checkbox
          key={o.value}
          label={o.label}
          checked={values.includes(o.value)}
          onChange={() => toggle(o.value)}
        />
      ))}
    </fieldset>
  );
}

/**
 * Checkbox (DS 461:48175): 20px, 4px corners, 0.5px Gray · 60; checked Link Blue with a white
 * check; a 24px Blue · 10 square behind it on hover; a 1px Navy focus ring 2px out; disabled
 * Navy · 20.
 */
export function Checkbox({
  label,
  checked,
  onChange,
  error = false,
  disabled = false,
}: {
  label: ReactNode;
  checked: boolean;
  onChange: () => void;
  /** Error Red outline and label. */
  error?: boolean;
  disabled?: boolean;
}) {
  return (
    <label
      className={cx(
        "flex min-w-[150px] items-start gap-3 text-sm leading-6",
        disabled
          ? "text-(--field-disabled) cursor-not-allowed"
          : error
            ? "text-(--field-error) cursor-pointer"
            : "text-(--table-fg) cursor-pointer",
      )}
    >
      <span className="relative mt-0.5 inline-flex shrink-0">
        <input
          type="checkbox"
          checked={checked}
          disabled={disabled}
          onChange={onChange}
          aria-invalid={error || undefined}
          className={cx(
            "size-(--checkbox-size) rounded-(--checkbox-radius) border-(--checkbox-border) peer m-0 cursor-pointer appearance-none border-[0.5px] bg-white transition-shadow",
            "enabled:not-checked:not-aria-invalid:hover:border-(--field-control-border-hover) enabled:hover:shadow-[0_0_0_3px_var(--field-hover-halo)]",
            "checked:bg-(--checkbox-checked-bg) checked:border-(--checkbox-checked-bg) checked:border",
            "aria-invalid:border-(--field-error) aria-invalid:border",
            "disabled:border-(--field-disabled) disabled:cursor-not-allowed",
            "focus-visible:outline-(--field-focus) focus-visible:outline-1 focus-visible:outline-offset-1",
          )}
        />
        <span className="text-(--checkbox-check) pointer-events-none absolute inset-0 hidden items-center justify-center peer-checked:flex peer-disabled:opacity-35">
          <CheckGlyph />
        </span>
      </span>
      <span className="flex-1">{label}</span>
    </label>
  );
}
