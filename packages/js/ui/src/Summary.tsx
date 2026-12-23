// Author: Mehzabeen Malik
//
// Summary panel: what opens under a work-queue row (Figma "UI – Dashboard" expanded row,
// 2340:19822). White cards on the open row's Blue · 10:
//
//   <SummaryPanel>                 the cards area (20px sides) and, under it, the band
//     <SummaryCard>                a white card; `size="sm"` has 12px corners
//     <SummaryStack>               cards one under another, as tall as the card beside them;
//                                  the card marked `fill` takes the height that is left
//       <SummaryColumns>           columns of fields with a hairline between them
//         <SummaryColumn>          fields stacked, first at the top and last at the bottom
//           <SummaryField label>   a label (S Regular, Gray · 60) over its value (L Semibold)
//       <SummaryText>              running text in a field (S Medium, Navy · 80)
//       <ProgressStat />           a progress bar with its percent and status word under it
//     <SummaryBand>                the white band at the bottom, 20px top corners
//       <RingStat />               a name, a status word and a ring with the percent
//
// The panel is a size container: its two halves sit side by side when it is wide and stack when
// it is not, whatever the page width. Values from the --summary-*, --tone-* and --ring-* tokens.

import type { ReactNode } from "react";
import { StatusBadge } from "./Badges";
import { ProgressBar, type ProgressTone } from "./ProgressBar";
import { cx } from "./cx";

export type SummaryTone = "on_track" | "at_risk" | "overdue";

const TONE_TEXT: Record<SummaryTone, string> = {
  on_track: "text-(--tone-on-track-fg)",
  at_risk: "text-(--tone-at-risk-fg)",
  overdue: "text-(--tone-overdue-fg)",
};

const RING: Record<SummaryTone, { track: string; arc: string; card: string }> = {
  on_track: {
    track: "stroke-(--ring-on-track-track)",
    arc: "stroke-(--ring-on-track)",
    card: "border-(--ring-card-border-on-track)",
  },
  at_risk: {
    track: "stroke-(--ring-at-risk-track)",
    arc: "stroke-(--ring-at-risk)",
    card: "border-(--ring-card-border-at-risk)",
  },
  overdue: {
    track: "stroke-(--ring-overdue-track)",
    arc: "stroke-(--ring-overdue)",
    card: "border-(--ring-card-border-overdue)",
  },
};

export function SummaryPanel({
  children,
  band,
  className,
}: {
  /** The cards on the tinted area. */
  children: ReactNode;
  /** The white band under them (a <SummaryBand>). */
  band?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cx("@container", className)}>
      <div className="@3xl:grid-cols-2 grid grid-cols-1 gap-4 px-5 pb-5">{children}</div>
      {band}
    </div>
  );
}

export function SummaryCard({
  children,
  size = "md",
  fill = false,
  className,
}: {
  children: ReactNode;
  /** "md" 16px corners (the main card), "sm" 12px. */
  size?: "md" | "sm";
  /** In a <SummaryStack>: take the height the other cards leave. */
  fill?: boolean;
  className?: string;
}) {
  return (
    <div
      className={cx(
        "bg-(--summary-card-bg) p-5",
        fill && "flex-1",
        size === "md" ? "rounded-(--summary-card-radius)" : "rounded-(--summary-card-radius-sm)",
        className,
      )}
    >
      {children}
    </div>
  );
}

/** Cards one under another (16px apart), as tall as the card beside them in the panel: give one
 * card `fill` and both halves of the panel end on the same line. */
export function SummaryStack({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("flex h-full flex-col gap-4", className)}>{children}</div>;
}

/** Two cards side by side in a <SummaryStack> (16px apart). */
export function SummaryPair({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("grid grid-cols-2 gap-4", className)}>{children}</div>;
}

/** Columns of fields with a 0.5px Light Blue · 40 rule between them. */
export function SummaryColumns({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cx(
        "divide-(--summary-divider) flex h-full divide-x-[0.5px] [&>*:first-child]:pl-0 [&>*:last-child]:pr-0 [&>*]:px-6",
        className,
      )}
    >
      {children}
    </div>
  );
}

export function SummaryColumn({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={cx("flex min-w-0 flex-1 flex-col justify-between gap-6", className)}>
      {children}
    </div>
  );
}

export function SummaryField({
  label,
  children,
  className,
  valueClassName,
}: {
  label: string;
  children: ReactNode;
  className?: string;
  /** For the value's box, e.g. a negative top margin to close the room a line height leaves. */
  valueClassName?: string;
}) {
  return (
    <div className={cx("flex min-w-0 flex-col gap-2", className)}>
      <span className="text-(--summary-label-fg) text-xs leading-4">{label}</span>
      <div
        className={cx(
          "text-(--summary-value-fg) text-base font-semibold leading-6",
          valueClassName,
        )}
      >
        {children}
      </div>
    </div>
  );
}

/** Running text as a field's value: S Medium, Navy · 80. */
export function SummaryText({ children }: { children: ReactNode }) {
  return (
    <span className="text-(--summary-text-fg) block text-xs font-medium leading-4">{children}</span>
  );
}

/** A status word in its colour: On Track teal, At Risk orange, Overdue red. */
export function ToneText({ tone, children }: { tone: SummaryTone; children: ReactNode }) {
  return <span className={cx("text-xs leading-4", TONE_TEXT[tone])}>{children}</span>;
}

const BAR_TONE: Record<SummaryTone, ProgressTone> = {
  on_track: "default",
  at_risk: "amber",
  overdue: "red",
};

export interface ProgressStatProps {
  /** 0 to 100. */
  value: number;
  /** What is measured, for screen readers, e.g. "Whitfield Cardiology progress". */
  label: string;
  tone: SummaryTone;
  /** The status word under the bar's end, e.g. "On Track". Leave out when the status is shown
   * elsewhere on the card. */
  status?: string;
}

/** A progress bar with "50%" under its start and, when given, the status word under its end. The
 * bar is amber when the case is at risk and red when it is overdue. */
export function ProgressStat({ value, label, tone, status }: ProgressStatProps) {
  const pct = Math.max(0, Math.min(100, Math.round(value)));
  return (
    <div className="flex flex-col gap-2">
      <ProgressBar value={pct} label={label} tone={BAR_TONE[tone]} />
      <div className="flex justify-between gap-2 text-xs leading-4">
        <span className="text-(--summary-text-fg) font-medium">{pct}%</span>
        {status && <ToneText tone={tone}>{status}</ToneText>}
      </div>
    </div>
  );
}

/** The white band of progress cards under the summary cards. */
export function SummaryBand({ children }: { children: ReactNode }) {
  return (
    <div className="bg-(--summary-band-bg) rounded-t-(--summary-band-radius) @6xl:grid-cols-5 @2xl:grid-cols-3 grid grid-cols-2 gap-4 p-5">
      {children}
    </div>
  );
}

export interface RingStatProps {
  /** What the ring measures, e.g. "Credit & Underwriting". */
  label: string;
  /** 0 to 100. */
  percent: number;
  tone: SummaryTone;
  /** The status word, e.g. "At Risk". */
  status: string;
}

const R = 29;
const CIRCUMFERENCE = 2 * Math.PI * R;

/** The DS Progress Circle (7566:1055): a 64px ring in the status colour with the percentage in
 * M Semibold 14/24, Navy · 80. `label` names what it measures, for screen readers. */
export function ProgressCircle({
  percent,
  tone,
  label,
}: {
  percent: number;
  tone: SummaryTone;
  label: string;
}) {
  const pct = Math.max(0, Math.min(100, Math.round(percent)));
  const ring = RING[tone];
  return (
    <div role="img" aria-label={label} className="size-(--ring-size) relative shrink-0">
      <svg viewBox="0 0 64 64" aria-hidden="true" className="size-full -rotate-90">
        <circle cx="32" cy="32" r={R} fill="none" strokeWidth="5" className={ring.track} />
        <circle
          cx="32"
          cy="32"
          r={R}
          fill="none"
          strokeWidth="5"
          strokeLinecap="round"
          strokeDasharray={CIRCUMFERENCE}
          strokeDashoffset={CIRCUMFERENCE * (1 - pct / 100)}
          className={ring.arc}
        />
      </svg>
      <span className="text-(--ring-fg) absolute inset-0 flex items-center justify-center text-base font-semibold leading-6">
        {pct}%
      </span>
    </div>
  );
}

/** One progress card: the name over its status word, and a 64px ring with the percent. */
export function RingStat({ label, percent, tone, status }: RingStatProps) {
  const pct = Math.max(0, Math.min(100, Math.round(percent)));
  const ring = RING[tone];
  return (
    <div
      className={cx(
        "bg-(--summary-card-bg) rounded-(--summary-card-radius-sm) min-h-(--summary-stat-height) flex items-start gap-2 border-[0.5px] p-4",
        ring.card,
      )}
    >
      <div className="flex min-w-0 flex-1 flex-col justify-between gap-2 self-stretch">
        <span className="text-(--summary-label-fg) text-xs leading-4">{label}</span>
        <StatusBadge tone={tone} className="min-w-[5.75rem] self-start">
          {status}
        </StatusBadge>
      </div>
      <ProgressCircle percent={pct} tone={tone} label={`${label}: ${pct}%, ${status}`} />
    </div>
  );
}
