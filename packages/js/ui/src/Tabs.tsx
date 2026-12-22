// Author: Mehzabeen Malik
//
// Tabs (Figma UI – Dashboard "Simple Tabs", 2237:36602): 32px apart, M Navy · 100, Semibold
// with a 3px Link Blue underline when selected, and an optional count tag, "My Queue [8]". Follows the WAI-ARIA tabs pattern: one tab stop, arrow keys,
// Home and End move between tabs (and select them). The caller renders the panel and gives it
// `id={panelId}` and `aria-labelledby={tabId(selected)}`. Values from the --tabs-* tokens.

import { useRef, type KeyboardEvent, type ReactNode } from "react";
import { CountTag } from "./Badges";
import { cx } from "./cx";

export interface TabItem<T extends string = string> {
  id: T;
  label: string;
  count?: number;
}

export interface TabsProps<T extends string = string> {
  items: TabItem<T>[];
  value: T;
  onChange: (id: T) => void;
  /** The tab list's name, e.g. "Queue views". */
  label: string;
  /** The panel the tabs control. */
  panelId: string;
  /** Prefix for each tab's id (`${idPrefix}-${tab.id}`). */
  idPrefix: string;
  className?: string;
}

export function tabId(idPrefix: string, id: string): string {
  return `${idPrefix}-${id}`;
}

export function Tabs<T extends string>({
  items,
  value,
  onChange,
  label,
  panelId,
  idPrefix,
  className,
}: TabsProps<T>) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const last = items.length - 1;
    const next =
      event.key === "ArrowRight"
        ? index === last
          ? 0
          : index + 1
        : event.key === "ArrowLeft"
          ? index === 0
            ? last
            : index - 1
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? last
              : null;
    if (next === null) return;
    event.preventDefault();
    const item = items[next];
    if (!item) return;
    onChange(item.id);
    refs.current[next]?.focus();
  }

  return (
    <div
      role="tablist"
      aria-label={label}
      className={cx(
        "gap-(--tabs-gap) border-(--tabs-border) flex flex-wrap border-b-[0.5px]",
        className,
      )}
    >
      {items.map((item, index) => {
        const selected = item.id === value;
        return (
          <button
            key={item.id}
            ref={(el) => {
              refs.current[index] = el;
            }}
            id={tabId(idPrefix, item.id)}
            type="button"
            role="tab"
            aria-selected={selected}
            aria-controls={panelId}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.id)}
            onKeyDown={(e) => onKeyDown(e, index)}
            className={cx(
              // Hover: a Blue · 5 background; focus: a 1px Navy box (DS Simple Tabs, 7501:393).
              "text-(--tabs-fg) rounded-t-(--control-hover-radius) -mx-2 -mb-[1.5px] inline-flex cursor-pointer items-center gap-2 border-b-[3px] px-2 pb-2 text-sm leading-6",
              "hover:bg-(--control-hover-bg) focus-visible:rounded-(--link-focus-radius) focus-visible:outline-(length:--focus-ring-width) focus-visible:outline-(--control-focus-ring) focus-visible:outline-offset-2",
              selected
                ? "border-(--tabs-indicator) font-semibold"
                : "border-transparent font-normal",
            )}
          >
            {item.label}
            {item.count !== undefined && <CountTag>{item.count}</CountTag>}
          </button>
        );
      })}
    </div>
  );
}

/** The sentence under the tabs that says what the open tab lists (S, Gray · 60). */
export function TabDescription({ children }: { children: ReactNode }) {
  return <p className="text-(--tabs-description-fg) m-0 mt-4 text-sm">{children}</p>;
}
