import { useRef, type KeyboardEvent } from "react";

export const CONSOLE_TABS = [
  { key: "readme", label: "Read me" },
  { key: "workflows", label: "Workflows" },
  { key: "start", label: "Start an onboarding" },
  { key: "inbox", label: "Inbox" },
  { key: "outbox", label: "Outbox" },
  { key: "actions", label: "Action Register" },
  { key: "configurator", label: "Configurator Engine" },
] as const;
export type TabKey = (typeof CONSOLE_TABS)[number]["key"];

export const tabId = (key: TabKey) => `console-tab-${key}`;
export const panelId = (key: TabKey) => `console-panel-${key}`;

/** The tab strip of the console: one tab in the Tab order, arrow keys, Home and End move between
 *  them (the WAI-ARIA tabs pattern). The panel it controls has `panelId(tab)`. */
export function ConsoleTabs({ tab, onChange }: { tab: TabKey; onChange: (next: TabKey) => void }) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    // From the tab that has the focus (the selected one when the focus is elsewhere in the strip).
    const focused = CONSOLE_TABS.findIndex((t) => refs.current[t.key] === event.target);
    const index = focused >= 0 ? focused : CONSOLE_TABS.findIndex((t) => t.key === tab);
    const last = CONSOLE_TABS.length - 1;
    const target =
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
    if (target === null) return;
    event.preventDefault();
    const next = CONSOLE_TABS[target];
    if (!next) return;
    onChange(next.key);
    refs.current[next.key]?.focus();
  }

  return (
    <div
      role="tablist"
      aria-label="Console sections"
      onKeyDown={onKeyDown}
      className="border-slate-20 mb-4 flex flex-wrap gap-1 border-b"
    >
      {CONSOLE_TABS.map((t) => (
        <button
          key={t.key}
          ref={(el) => {
            refs.current[t.key] = el;
          }}
          id={tabId(t.key)}
          role="tab"
          type="button"
          aria-selected={tab === t.key}
          aria-controls={tab === t.key ? panelId(t.key) : undefined}
          tabIndex={tab === t.key ? 0 : -1}
          onClick={() => onChange(t.key)}
          className={
            "px-3 py-2 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-700 " +
            (tab === t.key ? "border-b-2 border-sky-700 text-sky-800" : "text-slate-80")
          }
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}
