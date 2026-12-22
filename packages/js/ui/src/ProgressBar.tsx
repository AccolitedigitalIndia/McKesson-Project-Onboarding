// Author: Mehzabeen Malik
//
// ProgressBar: the design system's Progress Bar (7548:6784), a 6px rounded bar. Teal by default;
// amber when at risk, red when blocked, each on its own 10-step track. Values from the
// --progress-* tokens.

import { cx } from "./cx";

export type ProgressTone = "default" | "amber" | "red";

const TONES: Record<ProgressTone, { track: string; fill: string }> = {
  default: { track: "bg-(--progress-track)", fill: "bg-(--progress-fill)" },
  amber: { track: "bg-(--progress-amber-track)", fill: "bg-(--progress-amber-fill)" },
  red: { track: "bg-(--progress-red-track)", fill: "bg-(--progress-red-fill)" },
};

export interface ProgressBarProps {
  /** 0 to 100. */
  value: number;
  /** What is measured, for screen readers, e.g. "Credit progress". */
  label: string;
  tone?: ProgressTone;
  className?: string;
}

export function ProgressBar({ value, label, tone = "default", className }: ProgressBarProps) {
  const pct = Math.max(0, Math.min(100, Math.round(value)));
  const t = TONES[tone];
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuenow={pct}
      aria-valuemin={0}
      aria-valuemax={100}
      className={cx(
        "h-(--progress-height) w-full overflow-hidden rounded-full",
        t.track,
        className,
      )}
    >
      <div className={cx("h-full rounded-full", t.fill)} style={{ width: `${pct}%` }} />
    </div>
  );
}
