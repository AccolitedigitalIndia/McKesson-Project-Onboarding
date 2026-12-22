// Author: Mehzabeen Malik
//
// RadioList: a titled group of plain radio buttons with an optional count on the right (the
// queue filter drawer: "Owner · All owners 12 · Avery Chen 3"). Native radios, so arrow keys and
// screen readers work as usual. The design system's Radio Button (7628:59): 20px, a 0.5px Gray · 60
// ring; selected, a filled Link Blue circle with a 10px white centre; a 24px Blue · 10 square behind
// it on hover; a 1px Navy focus ring 2px out. Labels M Regular 14/24 Navy · 100, 12px from the
// radio.

import type { ReactNode } from "react";
import { cx } from "./cx";

export interface RadioListOption<T extends string = string> {
  value: T;
  label: ReactNode;
  count?: number;
}

export interface RadioListProps<T extends string = string> {
  legend: ReactNode;
  name: string;
  value: T;
  options: RadioListOption<T>[];
  onChange: (value: T) => void;
  /** A hairline under the group, between groups in the filter drawer (default true). */
  divider?: boolean;
  className?: string;
}

export function RadioList<T extends string>({
  legend,
  name,
  value,
  options,
  onChange,
  divider = true,
  className,
}: RadioListProps<T>) {
  return (
    <fieldset
      className={cx(
        "m-0 border-0 p-0",
        divider && "border-(--drawer-border) border-b-[0.5px] pb-5",
        className,
      )}
    >
      <legend className="type-body-m mb-1 p-0 font-semibold">{legend}</legend>
      <div className="mt-2 flex flex-col gap-2">
        {options.map((o) => (
          <label
            key={o.value}
            className="type-body-m text-(--radio-label) group flex cursor-pointer items-center gap-3"
          >
            {/* The 24px hover square around the 20px radio. */}
            <span className="rounded-(--checkbox-radius) group-hover:bg-(--control-hover-bg-strong) -m-0.5 grid size-6 shrink-0 place-items-center">
              <input
                type="radio"
                name={name}
                value={o.value}
                checked={o.value === value}
                onChange={() => onChange(o.value)}
                className={cx(
                  "border-(--radio-border) size-(--radio-list-size) m-0 grid shrink-0 cursor-pointer appearance-none place-items-center rounded-full border-[0.5px] bg-white",
                  "checked:border-(--radio-selected) checked:bg-(--radio-selected)",
                  "checked:after:size-2.5 checked:after:rounded-full checked:after:bg-white checked:after:content-['']",
                  "focus-visible:outline-(--control-focus-ring) focus-visible:outline-1 focus-visible:outline-offset-2",
                )}
              />
            </span>
            <span className="flex-1">{o.label}</span>
            {o.count !== undefined && (
              <span className="text-(--cc-muted-fg) min-w-5 text-right text-xs leading-4">
                {o.count}
              </span>
            )}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
