// Author: Mehzabeen Malik
//
// Badges from Figma "UI – Dashboard":
//   StatusBadge    On Track / At Risk / Overdue (2346:62819): the status icon, the label and,
//                  in the hero's Case Breakdown, a white Number Badge with the count
//   NumberBadge    the white count inside a Status Badge
//   CountTag       the count next to a tab or a filter title ("number tag", 7530:2310)
//   PriorityBadge  priority dots and the account's value
// Values from the --pill-*, --number-badge-*, --count-tag-* and --priority-* tokens; the icons
// and dots are the Figma files in @mckesson/design-tokens/icons.

import atRisk from "@mckesson/design-tokens/icons/status-at-risk.svg";
import onTrackTeal from "@mckesson/design-tokens/icons/status-on-track-teal.svg";
import overdue from "@mckesson/design-tokens/icons/status-overdue.svg";
import priorityHigh from "@mckesson/design-tokens/icons/priority-high.svg";
import priorityMedium from "@mckesson/design-tokens/icons/priority-medium.svg";
import priorityStandard from "@mckesson/design-tokens/icons/priority-standard.svg";
import type { ReactNode } from "react";
import { cx } from "./cx";
import { InfoGlyph } from "./glyphs";
import { PauseFilledIcon } from "./icons";

export type StatusTone = "on_track" | "at_risk" | "overdue" | "info" | "paused";

const STATUS: Record<StatusTone, { box: string; border: string; icon?: string }> = {
  // Teal, with the teal check badge (Figma 2577:43990).
  on_track: {
    box: "bg-(--pill-on-track-count-bg)",
    border: "border-(--pill-on-track-count-border)",
    icon: onTrackTeal,
  },
  at_risk: { box: "bg-(--pill-amber-bg)", border: "border-(--pill-amber-border)", icon: atRisk },
  overdue: { box: "bg-(--pill-red-bg)", border: "border-(--pill-red-border)", icon: overdue },
  info: { box: "bg-(--pill-blue-bg)", border: "border-(--pill-blue-border)" },
  // The SLA clock is stopped: grey, with a pause icon.
  paused: { box: "bg-(--pill-gray-bg)", border: "border-(--pill-gray-border)" },
};

export interface StatusBadgeProps {
  tone: StatusTone;
  children: ReactNode;
  /** A count on the right (the hero's Case Breakdown). */
  count?: number;
  /** Stretch, so badges in a column line up (Figma: 131px in the hero). */
  wide?: boolean;
  className?: string;
}

export function StatusBadge({ tone, children, count, wide, className }: StatusBadgeProps) {
  const counted = count !== undefined;
  // The Number Badge's outline is a step darker than the teal pill's own.
  const t = {
    ...STATUS[tone],
    number: tone === "on_track" ? "border-(--number-badge-on-track-border)" : STATUS[tone].border,
  };
  return (
    <span
      data-tone={tone}
      className={cx(
        "rounded-(--pill-radius) text-(--pill-fg) inline-flex items-center gap-1 whitespace-nowrap border-[0.5px] px-2 py-1 text-xs font-medium leading-4",
        counted && "justify-between gap-3",
        wide && "min-w-[8.1875rem]",
        t.box,
        t.border,
        className,
      )}
    >
      <span className="inline-flex items-center gap-1">
        {t.icon ? (
          <img src={t.icon} alt="" width={20} height={20} className="size-5 shrink-0" />
        ) : tone === "paused" ? (
          <span className="text-(--pill-gray-icon) inline-flex size-5 items-center justify-center">
            <PauseFilledIcon size={16} />
          </span>
        ) : (
          <span className="text-(--pill-blue-icon) inline-flex size-5 items-center justify-center">
            <InfoGlyph size={14} />
          </span>
        )}
        {children}
      </span>
      {counted && <NumberBadge className={t.number}>{count}</NumberBadge>}
    </span>
  );
}

export function NumberBadge({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span
      className={cx(
        "bg-(--number-badge-bg) text-(--number-badge-fg) inline-flex min-w-[1.8125rem] items-center justify-center rounded-full border-[0.5px] px-2 py-0.5 text-xs font-medium leading-4",
        className,
      )}
    >
      {children}
    </span>
  );
}

export function CountTag({
  children,
  active = false,
  className,
}: {
  children: ReactNode;
  /** 20px tall: a 16px line plus 2px above and below (the border sits inside). Link Blue text (a filter section with choices made); Navy · 80 otherwise. */
  active?: boolean;
  className?: string;
}) {
  return (
    <span
      className={cx(
        "bg-(--count-tag-bg) border-(--count-tag-border) inline-flex h-5 items-center justify-center rounded-full border-[0.5px] px-2 text-xs font-medium leading-4",
        active ? "text-(--count-tag-active-fg)" : "text-(--count-tag-fg)",
        className,
      )}
    >
      {children}
    </span>
  );
}

export type PriorityLevel = "high" | "medium" | "standard";

const DOTS: Record<PriorityLevel, string> = {
  high: priorityHigh,
  medium: priorityMedium,
  standard: priorityStandard,
};

export interface PriorityBadgeProps {
  level: PriorityLevel;
  /** The amount next to the dots, e.g. "$12M". */
  children: ReactNode;
  /** What the dots mean, for screen readers, e.g. "High priority". */
  label: string;
}

export function PriorityBadge({ level, children, label }: PriorityBadgeProps) {
  return (
    <span className="bg-(--priority-bg) border-(--priority-border) text-(--pill-fg) inline-flex items-center gap-2 whitespace-nowrap rounded-full border-[0.5px] px-2 py-1.5 text-xs font-medium leading-4">
      <img src={DOTS[level]} alt="" width={28} height={8} className="h-2 w-7 shrink-0" />
      <span className="sr-only">{label}, </span>
      {children}
    </span>
  );
}
