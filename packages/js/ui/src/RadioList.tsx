// Author: Mehzabeen Malik
//
// RadioList: a titled group of plain radio buttons with an optional count on the right (the
// queue filter drawer: "Owner · All owners 12 · Avery Chen 3"). Native radios, so arrow keys and
// screen readers work as usual. Uses the --radio-* tokens of the design system's radio.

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
      <legend className="mb-1 p-0 text-sm font-semibold leading-[21px]">{legend}</legend>
      <div className="mt-2 flex flex-col gap-2.5">
        {options.map((o) => (
          <label
            key={o.value}
            className="flex cursor-pointer items-center gap-2.5 text-sm leading-[21px]"
          >
            <input
              type="radio"
              name={name}
              value={o.value}
              checked={o.value === value}
              onChange={() => onChange(o.value)}
              className={cx(
                "border-(--radio-border) m-0 grid size-6 shrink-0 cursor-pointer appearance-none place-items-center rounded-full border",
                "checked:border-(--color-mck-mckesson-blue-100) checked:border-[1.5px]",
                "checked:after:bg-(--color-mck-mckesson-blue-100) checked:after:size-3 checked:after:rounded-full checked:after:content-['']",
                "focus-visible:outline-(--link-focus-ring) focus-visible:outline-2 focus-visible:outline-offset-2",
              )}
            />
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
