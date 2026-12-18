// The left rail. Dr. Patel's steps and a teammate's tasks use this same rail, so everyone
// moves through the portal the same way. On phones it folds into one disclosure button.

import { useState } from "react";
import { Button } from "@onboard/ui";
import { CUSTOMER } from "../data/journey";
import { progressPercent } from "../derive";
import { usePlayground } from "../state";
import { cx, FOCUS, usePortalUi, useMedia } from "../ui/common";

export interface RailItem {
  key: string;
  label: string;
  state: "Done" | "In progress" | "Not started";
  active: boolean;
  onSelect: () => void;
}

/**
 * One marker for a step or a sub-step, everywhere: a teal check when done, a half-filled blue ring
 * when started, a solid blue dot for the one you are on, an empty gray ring when not started.
 */
export function StepIcon({
  state,
  active = false,
  size = 20,
}: {
  state: RailItem["state"];
  active?: boolean;
  size?: number;
}) {
  const box = { width: size, height: size };
  if (state === "Done")
    return (
      <span
        aria-hidden="true"
        style={box}
        className="bg-mck-teal-60 flex shrink-0 items-center justify-center rounded-full text-white"
      >
        <svg
          viewBox="0 0 24 24"
          className="size-3/4"
          fill="none"
          stroke="currentColor"
          strokeWidth="3.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M5 12.5l4.5 4.5L19 7.5" />
        </svg>
      </span>
    );
  if (active)
    return (
      <span
        aria-hidden="true"
        style={box}
        className="border-mck-blue-100 bg-mck-blue-100 ring-mck-blue-100/20 flex shrink-0 items-center justify-center rounded-full border-2 ring-4"
      >
        <span className="size-1.5 rounded-full bg-white" />
      </span>
    );
  if (state === "In progress")
    return (
      <span
        aria-hidden="true"
        style={{
          ...box,
          background: "linear-gradient(90deg, var(--color-mck-blue-100) 50%, white 50%)",
        }}
        className="border-mck-blue-100 shrink-0 rounded-full border-2"
      />
    );
  return (
    <span
      aria-hidden="true"
      style={box}
      className="border-mck-gray-60 shrink-0 rounded-full border-2 bg-white"
    />
  );
}

/** Progress and Save and Exit live at the bottom of the rail and stay in view as it scrolls. */
function RailFooter() {
  const { s, role } = usePlayground();
  const { requestExit } = usePortalUi();
  const pct = progressPercent(role, s);
  return (
    <div className="flex shrink-0 flex-col gap-3 border-t border-[#c9dfeb] bg-[#ecf5f8] px-5 pb-5 pt-4">
      <div className="flex flex-col gap-1.5">
        <p className="type-body-s text-content-brand font-semibold">
          {CUSTOMER.practice} paperwork progress
        </p>
        <div
          role="progressbar"
          aria-label="Your progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          className="h-2 w-full overflow-hidden rounded-full bg-white"
        >
          <div className="bg-mck-teal-60 h-full rounded-full" style={{ width: `${pct}%` }} />
        </div>
        <p className="type-body-s text-content-brand">
          <span className="font-semibold">{pct}%</span> complete
        </p>
      </div>
      <Button variant="secondary" fullWidth onClick={requestExit}>
        Save and Exit
      </Button>
    </div>
  );
}

/** Phones: one slim line of progress, with Save and Exit as a plain link, not a card. */
function MobileProgress() {
  const { s, role } = usePlayground();
  const { requestExit } = usePortalUi();
  const pct = progressPercent(role, s);
  return (
    <div className="mt-2 flex flex-col gap-1 px-1">
      <div
        role="progressbar"
        aria-label="Your progress"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        className="h-1.5 w-full overflow-hidden rounded-full bg-[#dbe9f1]"
      >
        <div className="bg-mck-teal-60 h-full rounded-full" style={{ width: `${pct}%` }} />
      </div>
      <div className="flex items-center justify-between gap-3">
        <p className="type-body-s text-content-muted">
          <span className="text-content-brand font-semibold">{pct}%</span> complete
        </p>
        <button
          type="button"
          onClick={requestExit}
          className={cx(
            "type-body-s text-content-link border-mck-blue-40 flex min-h-11 shrink-0 cursor-pointer items-center rounded-full border bg-white px-4 font-semibold hover:bg-[#eef8fe]",
            FOCUS,
          )}
        >
          Save and Exit
        </button>
      </div>
    </div>
  );
}

export function SideRail({
  title,
  ariaLabel,
  mobileLabel,
  items,
}: {
  title: string;
  ariaLabel: string;
  /** What the collapsed button says on a phone. */
  mobileLabel: string;
  items: RailItem[];
}) {
  const wide = useMedia("(min-width: 1024px)");
  const [open, setOpen] = useState(false);
  const list = (
    <div className="rounded-t-2xl bg-[#ecf5f8] pt-3">
      <p className="text-mck-navy-80 px-5 pb-2 text-xs font-semibold uppercase tracking-[1.5px]">
        {title}
      </p>
      <ol>
        {items.map((it) => (
          <li key={it.key}>
            <button
              type="button"
              aria-current={it.active ? "step" : undefined}
              onClick={() => {
                it.onSelect();
                setOpen(false);
              }}
              className={cx(
                "flex min-h-11 w-full cursor-pointer items-center gap-3 border-l-4 px-4 py-2 text-left text-[0.9375rem] leading-snug",
                it.active
                  ? "border-mck-blue-100 text-mck-blue-100 bg-white font-semibold"
                  : "text-mck-navy-100 border-transparent hover:bg-white/60",
                FOCUS,
              )}
            >
              <StepIcon state={it.state} active={it.active} />
              <span className="min-w-0 flex-1">
                {it.label}
                {it.state === "In progress" && (
                  <span className="text-content-muted block text-xs font-normal">In progress</span>
                )}
              </span>
              <span className="sr-only">{it.state}</span>
            </button>
          </li>
        ))}
      </ol>
    </div>
  );
  const footer = <RailFooter />;
  if (wide)
    return (
      <nav
        aria-label={ariaLabel}
        className="flex flex-col overflow-hidden rounded-2xl bg-[#ecf5f8]"
      >
        {list}
        {footer}
      </nav>
    );
  return (
    <nav aria-label={ariaLabel}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls="steps-list"
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => {
          if (e.key === "Escape") setOpen(false);
        }}
        className={cx(
          "type-body-m text-content-brand bg-surface-default border-border-default flex min-h-11 w-full cursor-pointer items-center justify-between gap-3 rounded-full border px-4 text-left font-medium",
          FOCUS,
        )}
      >
        <span>{mobileLabel}</span>
        <svg
          viewBox="0 0 24 24"
          className={cx(
            "size-5 shrink-0 transition-transform motion-reduce:transition-none",
            open && "rotate-180",
          )}
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M6 9l6 6 6-6" />
        </svg>
      </button>
      {open && (
        <div id="steps-list" className="mt-2">
          {list}
        </div>
      )}
      <MobileProgress />
    </nav>
  );
}
