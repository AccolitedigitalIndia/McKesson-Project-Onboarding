// A tab list with the arrow-key behavior screen reader users expect (roving tabindex).

import { useRef, type ReactNode } from "react";
import { cx, FOCUS } from "./common";

export interface TabDef {
  id: string;
  label: ReactNode;
}

export function tabId(prefix: string, id: string) {
  return `${prefix}-tab-${id}`;
}
export function panelId(prefix: string, id: string) {
  return `${prefix}-panel-${id}`;
}

export function Tabs({
  prefix,
  tabs,
  value,
  onChange,
  label,
  className,
}: {
  prefix: string;
  tabs: TabDef[];
  value: string;
  onChange: (id: string) => void;
  label: string;
  className?: string;
}) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  function onKey(e: React.KeyboardEvent, i: number) {
    let n = i;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") n = (i + 1) % tabs.length;
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") n = (i - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") n = 0;
    else if (e.key === "End") n = tabs.length - 1;
    else return;
    e.preventDefault();
    e.stopPropagation();
    onChange(tabs[n].id);
    refs.current[tabs[n].id]?.focus();
  }
  return (
    <div
      role="tablist"
      aria-label={label}
      className={cx("border-mck-blue-40 flex flex-wrap gap-x-8 border-b-[0.5px]", className)}
    >
      {tabs.map((t, i) => {
        const on = t.id === value;
        return (
          <button
            key={t.id}
            ref={(el) => {
              refs.current[t.id] = el;
            }}
            role="tab"
            id={tabId(prefix, t.id)}
            aria-selected={on}
            aria-controls={panelId(prefix, t.id)}
            tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.id)}
            onKeyDown={(e) => onKey(e, i)}
            className={cx(
              "text-mck-navy-100 -mb-[0.5px] min-h-11 cursor-pointer border-b-[3px] text-sm",
              on
                ? "border-mck-blue-100 font-semibold"
                : "hover:border-mck-blue-40 border-transparent font-normal",
              FOCUS,
            )}
          >
            {t.label}
          </button>
        );
      })}
    </div>
  );
}
